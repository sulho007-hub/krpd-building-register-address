"""KRPD 서버: /healthz 공개, /mcp·/v1/* 키 게이트 필수.

/mcp 는 MCP JSON-RPC 규격(initialize·tools/list·tools/call·ping).
도구: resolve_address(주소->지역코드), building_summary(주소->건물 요약),
building_query(주소+종류->건축물대장 10종 원본).
본조회는 DATA_GO_KR_KEY 환경변수가 있어야 동작한다.
"""
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from address_resolver import ResolveError, resolve_address
from building_register import (BuildingError, building_summary_by_address,
                               bulk_resolve, query)
from key_gate import KeyGate

VERSION = "1.1.0"
gate = KeyGate()

TOOLS = [
    {"name": "resolve_address",
     "description": "한국 주소 한 줄(도로명/지번)을 건축물대장 지역코드"
                    "(sigungu_cd, bjdong_cd, bun, ji)로 변환",
     "inputSchema": {"type": "object", "properties": {
         "address": {"type": "string", "description": "예: 경기도 안양시 만안구 안양동 841-22"}},
         "required": ["address"]}},
    {"name": "building_summary",
     "description": "주소 한 줄로 건축물대장 표제부 건물 요약 조회"
                    "(주용도·층수·면적·세대수·사용승인일 등)",
     "inputSchema": {"type": "object", "properties": {
         "address": {"type": "string"}}, "required": ["address"]}},
    {"name": "building_query",
     "description": "주소 한 줄로 건축물대장 10종 중 하나 조회. kind: basis, "
                    "recap_title, title, floor, attached_jibun, expos_area, "
                    "septic, house_price, expos, jijigu",
     "inputSchema": {"type": "object", "properties": {
         "address": {"type": "string"}, "kind": {"type": "string", "default": "title"}},
         "required": ["address"]}},
]


def call_tool(name, args):
    address = (args or {}).get("address")
    if not address:
        raise ValueError("address가 필요합니다")
    if name == "resolve_address":
        return resolve_address(address)
    if name == "building_summary":
        return building_summary_by_address(address)
    if name == "building_query":
        resolved = resolve_address(address)
        out = query((args or {}).get("kind") or "title", resolved)
        out["resolved"] = resolved
        return out
    raise ValueError(f"모르는 도구: {name}")


def handle_mcp(payload):
    """JSON-RPC 요청 dict -> 응답 dict (알림이면 None)."""
    method = payload.get("method")
    rid = payload.get("id")
    if method and method.startswith("notifications/"):
        return None
    def ok(result):
        return {"jsonrpc": "2.0", "id": rid, "result": result}
    def err(code, message):
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": message}}
    if method == "initialize":
        return ok({"protocolVersion": (payload.get("params") or {}).get(
                       "protocolVersion", "2024-11-05"),
                   "capabilities": {"tools": {}},
                   "serverInfo": {"name": "krpd-building-register", "version": VERSION}})
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": TOOLS})
    if method == "tools/call":
        params = payload.get("params") or {}
        try:
            result = call_tool(params.get("name"), params.get("arguments") or {})
        except (ResolveError, BuildingError) as e:
            return ok({"content": [{"type": "text", "text": json.dumps(
                {"error": e.code, "message": str(e)}, ensure_ascii=False)}],
                "isError": True})
        except ValueError as e:
            return err(-32602, str(e))
        return ok({"content": [{"type": "text",
                                 "text": json.dumps(result, ensure_ascii=False)}],
                   "structuredContent": result, "isError": False})
    return err(-32601, f"모르는 메서드: {method}")


def _presented_key(headers):
    auth = headers.get("Authorization") or ""
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return (headers.get("x-api-key") or "").strip() or None


def handle_request(method, path, headers, body, ip):
    """(status, obj) 반환. 시험에서 직접 호출 가능."""
    if path == "/healthz":
        return 200, {"ok": True, "version": VERSION,
                     "tools": [t["name"] for t in TOOLS],
                     "building_query_ready": bool(
                         os.environ.get("DATA_GO_KR_KEY")
                         or os.environ.get("BUILDING_HUB_KEY"))}
    if not (path.startswith("/mcp") or path.startswith("/v1/")):
        return 404, {"error": "not_found"}
    status, info = gate.check(_presented_key(headers), ip)
    if status != 200:
        return status, info
    try:
        payload = json.loads(body or b"{}")
    except (json.JSONDecodeError, TypeError):
        return 400, {"error": "bad_json"}
    if path.startswith("/mcp"):
        resp = handle_mcp(payload)
        return (202, {}) if resp is None else (200, resp)
    # /v1/resolve, /v1/building, /v1/query
    if path == "/v1/bulk":
        addresses = payload.get("addresses") or []
        if not isinstance(addresses, list) or not addresses:
            return 400, {"error": "addresses_required", "usage": info}
        if len(addresses) > 500:
            return 400, {"error": "too_many", "max": 500, "usage": info}
        return 200, {"result": bulk_resolve(addresses), "usage": info}
    tool = {"/v1/resolve": "resolve_address", "/v1/building": "building_summary",
            "/v1/building/by-address": "resolve_address",
            "/v1/query": "building_query"}.get(path)
    if tool is None:
        return 404, {"error": "not_found"}
    try:
        result = call_tool(tool, payload)
    except (ResolveError, BuildingError) as e:
        return 422, {"error": e.code, "message": str(e),
                     "candidates": getattr(e, "candidates", []), "usage": info}
    except ValueError as e:
        return 400, {"error": "bad_request", "message": str(e), "usage": info}
    out = {"result": result, "usage": info}
    if tool == "resolve_address":
        out["resolved"] = result  # 이전 버전 응답 형태 유지
    return 200, out


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # 주소 원문 로그 금지
        pass

    def _handle(self, method):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        status, obj = handle_request(method, self.path, self.headers, body,
                                     self.client_address[0])
        data = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8787"))
    print(f"listening on 127.0.0.1:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
