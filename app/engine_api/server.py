"""「조건 시험」 로컬 서버 — 정적 화면과 계산 API를 같은 주소로 제공 (DECISIONS D-030, 계약 app/contracts/).

    python -m app.engine_api.server            # http://127.0.0.1:8765/
    python -m app.engine_api.server --port 9000

표준 라이브러리만 쓴다(추가 설치 없음). 이 컴퓨터(127.0.0.1)에서만 열리고, 로그인·저장 기능은 없다.
- GET  /api/catalog     입력 카탈로그
- POST /api/calculate   계산 (본문 = calculation-request JSON)
- GET  /<폴더>/...       app/ 아래 STATIC_DIRS 폴더의 파일만 (엔진 소스·상위 폴더는 내주지 않음)
- GET  /                 /frontend/condition.html로 이동
"""
from __future__ import annotations

import argparse
import json
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from app.engine_api.service import catalog, error_body, handle

APP_DIR = Path(__file__).resolve().parents[1]
STATIC_DIRS = ("frontend", "static-data", "contracts")
HOME = "/frontend/condition.html"
MAX_BODY = 64 * 1024          # 요청은 8개 값뿐이라 충분
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".mjs": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".json": "application/json; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png",
         ".md": "text/markdown; charset=utf-8"}   # Windows 레지스트리의 .js 형식이 틀리면 ES 모듈이 안 읽혀서 고정


class Handler(SimpleHTTPRequestHandler):
    server_version = "AFPKCondition/1.0"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(APP_DIR), **kwargs)

    def guess_type(self, path):
        return TYPES.get(Path(path).suffix.lower()) or super().guess_type(path)

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    def _json(self, status: int, body: dict) -> None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _not_found(self) -> None:
        self._json(404, error_body("not_found", f"없는 경로: {urlsplit(self.path).path}"))

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/api/catalog":
            return self._json(200, catalog())
        if path.startswith("/api/"):
            return self._not_found()
        if path in ("/", "/index.html"):
            self.send_response(HTTPStatus.FOUND)
            self.send_header("Location", HOME)
            self.send_header("Content-Length", "0")
            return self.end_headers()
        if not self._allowed():
            return self._not_found()
        return super().do_GET()

    def _allowed(self) -> bool:
        """실제 파일 위치(퍼센트 인코딩·.. 풀린 뒤)가 STATIC_DIRS 안인지. 경로 문자열만 보면 %2e%2e로 빠져나감."""
        target = Path(self.translate_path(self.path)).resolve()
        return any(target.is_relative_to((APP_DIR / d).resolve()) for d in STATIC_DIRS)

    def list_directory(self, path):
        self._not_found()           # 폴더 목록은 보여 주지 않는다
        return None

    def do_HEAD(self):
        return super().do_HEAD() if self._allowed() else self._not_found()

    def do_POST(self):
        if urlsplit(self.path).path != "/api/calculate":
            return self._not_found()
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if n < 0 or n > MAX_BODY:
            self.close_connection = True      # 본문은 읽지 않고 연결을 닫는다
            return self._json(413, error_body("invalid_request", f"요청 본문은 {MAX_BODY}바이트 이하"))
        try:
            request = json.loads(self.rfile.read(n).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return self._json(400, error_body("invalid_request", "요청 본문이 JSON이 아님"))
        try:
            status, body = handle(request)
        except Exception as e:      # 예상 못 한 엔진 오류도 계약 형식으로 돌려준다
            status, body = 500, error_body("engine_error", f"엔진 실행 오류: {type(e).__name__}: {e}")
        return self._json(status, body)

    def _method_not_allowed(self):
        self._json(405, error_body("invalid_request", f"허용되지 않은 메서드: {self.command}"))

    do_PUT = do_DELETE = do_PATCH = _method_not_allowed


def make_server(host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), Handler)


def main() -> None:
    p = argparse.ArgumentParser(description="조건 시험 로컬 서버 (127.0.0.1 전용)")
    p.add_argument("--port", type=int, default=8765)
    args = p.parse_args()
    srv = make_server(port=args.port)
    print(f"조건 시험 서버: http://127.0.0.1:{srv.server_port}/  (끝내려면 Ctrl+C)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
