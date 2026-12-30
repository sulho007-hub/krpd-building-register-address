"""KRPD 서버 골격: /healthz 공개, /mcp·/v1/* 키 게이트 필수.

도구 building_register_by_address 는 주소 변환까지 실제로 수행한다.
건축물대장 본조회(공공데이터포털 키 필요)는 코드 변환 결과를 받아 붙이는 자리만 둔다.
"""
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from address_resolver import ResolveError, resolve_address
from key_gate import KeyGate

gate = KeyGate()


def _presented_key(headers):
    auth = headers.get("Authorization") or ""
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return (headers.get("x-api-key") or "").strip() or None


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # 주소 원문 로그 금지
        pass

    def _send(self, status, obj):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/healthz":
            return self._send(200, {"ok": True})
        return self._guarded()

    def do_POST(self):
        return self._guarded()

    def _guarded(self):
        if not (self.path.startswith("/mcp") or self.path.startswith("/v1/")):
            return self._send(404, {"error": "not_found"})
        status, info = gate.check(_presented_key(self.headers), self.client_address[0])
        if status != 200:
            return self._send(status, info)
        length = int(self.headers.get("Content-Length") or 0)
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            return self._send(400, {"error": "bad_json"})
        address = (payload.get("address")
                   or ((payload.get("params") or {}).get("arguments") or {}).get("address"))
        if not address:
            return self._send(400, {"error": "address_required", "usage": info})
        try:
            resolved = resolve_address(address)
        except ResolveError as e:
            return self._send(422, {"error": e.code, "message": str(e),
                                    "candidates": e.candidates, "usage": info})
        return self._send(200, {"resolved": resolved, "usage": info})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8787"))
    print(f"listening on 127.0.0.1:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
