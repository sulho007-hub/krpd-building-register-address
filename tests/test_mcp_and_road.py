"""MCP 규격 + 도로명 무료 폴백(고정 자료) + 오프라인 변형 시험."""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("KRPD_KEY_STORE", "/tmp/krpd-test-keys.json")
from address_resolver import _resolve_nominatim, _resolve_offline
import server

checks = []
def check(name, cond):
    checks.append((name, bool(cond)))
    print("OK " if cond else "FAIL", name)

# 오프라인 변형: 번지 표기, 시도 생략, 산 번지
r = _resolve_offline("경기도 안양시 만안구 안양동 841-22번지")
check("번지 표기", r["bun"] == "841" and r["ji"] == "22")
r = _resolve_offline("종로구 청운동 1")
check("시도 생략", r["sigungu_cd"] == "11110" and r["bjdong_cd"] == "10100")
r = _resolve_offline("경기도 안양시 만안구 안양동 산 12-3")
check("산 번지 plat_gb_cd=1", r["plat_gb_cd"] == "1" and r["bun"] == "12")

# 도로명 폴백: 행정동 역삼1동 -> 법정동 역삼동, 번/지 없음
fixture = [{"address": {"house_number": "152", "road": "테헤란로",
                        "suburb": "역삼1동", "borough": "강남구",
                        "city": "서울특별시"}}]
r = _resolve_nominatim("서울특별시 강남구 테헤란로 152", search=lambda a: fixture)
check("도로명->법정동", r and r["sigungu_cd"] == "11680" and r["needs_bun"] is True)
check("출처 표시", r and "OpenStreetMap" in r["attribution"])
wrong = [{"address": {"house_number": "999", "road": "테헤란로",
                      "suburb": "역삼1동", "borough": "강남구", "city": "서울특별시"}}]
check("건물번호 다르면 채택 안 함",
      _resolve_nominatim("서울특별시 강남구 테헤란로 152", search=lambda a: wrong) is None)

# MCP 규격
resp = server.handle_mcp({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                          "params": {"protocolVersion": "2024-11-05"}})
check("MCP initialize", resp["result"]["serverInfo"]["name"] == "krpd-building-register")
resp = server.handle_mcp({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
check("MCP tools/list 3종", len(resp["result"]["tools"]) == 3)
resp = server.handle_mcp({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                          "params": {"name": "resolve_address",
                                     "arguments": {"address": "서울특별시 종로구 청운동 1"}}})
body = json.loads(resp["result"]["content"][0]["text"])
check("MCP tools/call 변환", body["sigungu_cd"] == "11110" and resp["result"]["isError"] is False)
resp = server.handle_mcp({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                          "params": {"name": "building_summary",
                                     "arguments": {"address": "서울특별시 종로구 청운동 1"}}})
# 키가 없으면 need_data_key 오류를 isError로 정직하게 반환
check("본조회 키 없으면 오류 표시",
      resp["result"]["isError"] is True or "buildings" in resp["result"]["content"][0]["text"])
check("알림은 응답 없음",
      server.handle_mcp({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None)

# HTTP 층: healthz 공개, 무키 401
status, obj = server.handle_request("GET", "/healthz", {}, b"", "127.0.0.1")
check("healthz 공개", status == 200 and obj["ok"] is True)
status, _ = server.handle_request("POST", "/mcp", {}, b"{}", "127.0.0.1")
check("무키 MCP 401", status == 401)

passed = sum(1 for _, ok in checks if ok)
print(f"{passed}/{len(checks)} 통과")
sys.exit(0 if passed == len(checks) else 1)
