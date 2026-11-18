"""「조건 시험」 로컬 서버 테스트 (app/engine_api/server.py). 빈 포트에 띄워 실제 HTTP로 확인한다."""
import http.client
import json
import threading
import urllib.error
import urllib.request

import pytest

from app.engine_api.server import make_server
from app.engine_api.service import CONTRACT_VERSION


@pytest.fixture(scope="module")
def base():
    srv = make_server(port=0)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()
    srv.server_close()


def call(url, data=None, method=None, raw=None):
    body = raw if raw is not None else (json.dumps(data).encode() if data is not None else None)
    rq = urllib.request.Request(url, data=body, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(rq) as r:
            return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


def test_catalog_and_calculate(base):
    st, h, b = call(base + "/api/catalog")
    cat = json.loads(b)
    assert st == 200 and h["Content-Type"].startswith("application/json") and h["Cache-Control"] == "no-store"
    d = next(s for s in cat["scenarios"] if s["code"] == cat["default_scenario"])["defaults"]
    st, _, b = call(base + "/api/calculate", {"contract_version": CONTRACT_VERSION, "scenario": cat["default_scenario"],
                                              "inputs": d})
    body = json.loads(b)
    assert st == 200 and body["status"] == "ok" and body["verdict"]["failed"] is False


def test_calculate_errors(base):
    st, _, b = call(base + "/api/calculate", {"contract_version": CONTRACT_VERSION, "scenario": "x", "inputs": {}})
    assert st == 400 and json.loads(b)["error"]["code"] == "unknown_scenario"
    st, _, b = call(base + "/api/calculate", raw=b"{not json")
    assert st == 400 and json.loads(b)["error"]["code"] == "invalid_request"
    conn = http.client.HTTPConnection(base.removeprefix("http://"))
    conn.putrequest("POST", "/api/calculate")
    conn.putheader("Content-Length", str(64 * 1024 + 1))     # 본문을 보내기 전에 크기만으로 거절
    conn.endheaders()
    assert conn.getresponse().status == 413
    conn.close()
    st, _, b = call(base + "/api/calculate", {}, method="PUT")
    assert st == 405 and json.loads(b)["error"]["code"] == "invalid_request"
    st, _, b = call(base + "/api/calculate")
    assert st == 404 and json.loads(b)["error"]["code"] == "not_found"


def test_static_only_allowed_folders(base):
    st, h, b = call(base + "/contracts/examples/catalog.json")
    assert st == 200 and h["Content-Type"].startswith("application/json") and json.loads(b)["contract_version"]
    for path in ("/engine_api/service.py", "/plan.md", "/frontend/../engine_api/service.py",
                 "/contracts/%2e%2e/engine_api/service.py", "/contracts/%2E%2E/%2E%2E/run.py",
                 "/contracts/..%5cengine_api%5cservice.py", "/contracts/", "/api/nothing"):
        st, _, _ = call(base + path)
        assert st == 404, path


def test_root_redirects_to_condition_page(base):
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    opener = urllib.request.build_opener(NoRedirect)
    with pytest.raises(urllib.error.HTTPError) as e:
        opener.open(base + "/")
    assert e.value.code == 302 and e.value.headers["Location"] == "/frontend/condition.html"


def test_js_served_as_javascript(base, tmp_path, monkeypatch):
    """ES 모듈은 JavaScript 형식으로 와야 브라우저가 실행한다 (Windows .js 레지스트리 문제 방지)."""
    from app.engine_api import server
    monkeypatch.setattr(server, "APP_DIR", tmp_path)
    (tmp_path / "frontend").mkdir()
    (tmp_path / "frontend" / "m.js").write_text("export const a = 1;", encoding="utf-8")
    st, h, _ = call(base + "/frontend/m.js")
    assert st == 200 and h["Content-Type"].startswith("text/javascript")
