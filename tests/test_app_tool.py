"""통합 도구(app/tool, D-035) 묶음이 원본과 같은지 검사.

브라우저 계산 자체는 app/tool/check.html에서 대조한다(서버 응답과 22건 모두 같음, 2026-11-01).
여기서는 그 대조의 전제 — 묶음 안 엔진 파일·대조표·사본이 지금 원본과 같은지 — 를 본다.
원본을 고친 뒤 이 테스트가 실패하면 `python -m app.tool.build`로 다시 만든다.
"""
import hashlib
import json
import zipfile

from app.engine_api import service
from app.tool.build import ENGINE_FILES, LIB_FILES, TOOL
from model.config import ROOT

REBUILD = "원본이 바뀌었습니다. python -m app.tool.build 로 다시 만드세요."


def _strip(body):
    body = json.loads(json.dumps(body))
    for k in ("computed_at", "elapsed_ms", "git_commit", "git_dirty"):
        body.get("meta", {}).pop(k, None)
    return body


def test_engine_zip_matches_sources():
    with zipfile.ZipFile(TOOL / "engine" / "engine.zip") as z:
        names = set(z.namelist())
        for p in ENGINE_FILES:
            name = p.relative_to(ROOT).as_posix()
            assert name in names, name
            assert z.read(name) == p.read_bytes(), f"{name}: {REBUILD}"
        assert {"run.py", "app/__init__.py"} <= names


def test_build_info_lists_zip_contents():
    info = json.loads((TOOL / "engine" / "build_info.json").read_text(encoding="utf-8"))
    with zipfile.ZipFile(TOOL / "engine" / "engine.zip") as z:
        assert set(info["files"]) == set(z.namelist())
        for name, digest in info["files"].items():
            assert hashlib.sha256(z.read(name)).hexdigest() == digest


def test_copies_match_sources():
    assert (TOOL / "data" / "results.json").read_bytes() == (ROOT / "app" / "static-data" / "results.json").read_bytes(), REBUILD
    for p in LIB_FILES:
        assert (TOOL / "lib" / p.name).read_bytes() == p.read_bytes(), f"{p.name}: {REBUILD}"
    for p in (ROOT / "app" / "contracts" / "examples").glob("*.json"):
        assert (TOOL / "data" / "examples" / p.name).read_bytes() == p.read_bytes(), f"{p.name}: {REBUILD}"


def test_check_cases_match_current_engine():
    cases = json.loads((TOOL / "data" / "check_cases.json").read_text(encoding="utf-8"))
    assert len(cases) == 15 and {c["request"]["scenario"] for c in cases} == {
        "02a_home_2034", "02_base_proposal", "02c_home_2034_360m"}   # 최종안 대안 A·B·C (D-041)
    for case in cases:
        status, body = service.handle(case["request"])
        assert status == case["http_status"], case["name"]
        assert _strip(body) == _strip(case["response"]), f"{case['name']}: {REBUILD}"


def test_page_references_exist():
    html = (TOOL / "index.html").read_text(encoding="utf-8")
    for ref in ("./lib/condition.css", "./tool.css", "./src/app.mjs", "./check.html"):
        assert ref in html
        assert (TOOL / ref[2:]).exists(), ref
    for p in ("engine-worker.js", "src/engine.mjs", "src/maps.mjs"):
        assert (TOOL / p).exists(), p
