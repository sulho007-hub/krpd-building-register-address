"""본조회 연결 시험: XML/JSON 파싱, 요약, 도로명 대조, 변경감지 (고정 자료)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["DATA_GO_KR_KEY"] = "test-key"
import building_register as br

XML = """<?xml version="1.0" encoding="UTF-8"?>
<response><header><resultCode>00</resultCode><resultMsg>NORMAL SERVICE.</resultMsg></header>
<body><items>
<item><bldNm>테스트타워</bldNm><platPlc>경기도 안양시 만안구 안양동 841-22</platPlc>
<newPlatPlc>경기도 안양시 만안구 안양로 1</newPlatPlc><mainPurpsCdNm>업무시설</mainPurpsCdNm>
<strctCdNm>철근콘크리트구조</strctCdNm><grndFlrCnt>10</grndFlrCnt><ugrndFlrCnt>2</ugrndFlrCnt>
<hhldCnt>0</hhldCnt><platArea>1000.5</platArea><archArea>600</archArea><totArea>8000</totArea>
<bcRat>60</bcRat><vlRat>800</vlRat><useAprDay>20200101</useAprDay>
<regstrKindCdNm>일반건축물</regstrKindCdNm><mgmBldrgstPk>PK1</mgmBldrgstPk></item>
<item><bldNm>옆건물</bldNm><platPlc>경기도 안양시 만안구 안양동 900</platPlc>
<newPlatPlc>경기도 안양시 만안구 안양로 99</newPlatPlc><mgmBldrgstPk>PK2</mgmBldrgstPk></item>
</items><totalCount>2</totalCount></body></response>"""

checks = []
def check(name, cond):
    checks.append((name, bool(cond)))
    print("OK " if cond else "FAIL", name)

items, total = br.parse_items(XML)
check("XML 파싱 2건", total == 2 and items[0]["bldNm"] == "테스트타워")

items2, _ = br.parse_items({"response": {"header": {"resultCode": "00"},
    "body": {"items": {"item": {"bldNm": "단일"}}, "totalCount": 1}}})
check("JSON 단일 item", items2[0]["bldNm"] == "단일")

try:
    br.parse_items('{"OpenAPI_ServiceResponse":{"cmmMsgHeader":'
                   '{"returnReasonCode":"30","returnAuthMsg":"등록되지 않은 서비스키"}}}')
    check("키 오류 예외", False)
except br.BuildingError as e:
    check("키 오류 예외", "30" in str(e))

params = br.build_params({"sigungu_cd": "41171", "bjdong_cd": "10100",
                          "bun": "841", "ji": "22", "plat_gb_cd": "0"})
check("번/지 4자리 채움", params["bun"] == "0841" and params["ji"] == "0022")
params2 = br.build_params({"sigungu_cd": "41171", "bjdong_cd": "10100", "bun": None})
check("번 없으면 생략(동 전체 조회)", "bun" not in params2)
check("오퍼레이션 10종", len(br.OPERATIONS) == 10)

summary = br.summarize_title(items[0])
check("요약 층수/면적", summary["지상층수"] == 10 and summary["연면적_m2"] == 8000)

# 도로명 대조: needs_bun이면 일치 건물만
orig_resolve = br.resolve_address
br.resolve_address = lambda a: {"sigungu_cd": "41171", "bjdong_cd": "10100",
                                "bun": None, "ji": None, "needs_bun": True,
                                "road_addr": "경기도 안양시 만안구 안양로 1"}
out = br.building_summary_by_address("경기도 안양시 만안구 안양로 1",
                                     opener=lambda req: XML.encode())
br.resolve_address = orig_resolve
check("도로명 대조 1건만", len(out["buildings"]) == 1
      and out["buildings"][0]["건물명"] == "테스트타워")

# 변경감지
old = br.snapshot({"buildings": [summary]})
changed = dict(summary, 세대수=120)
new = br.snapshot({"buildings": [changed]})
diff = br.diff_snapshots(old, new)
check("변경감지 세대수", diff["changed"] and diff["changes"][0]["항목"] == "세대수"
      and diff["changes"][0]["이후"] == 120)
check("무변경 감지", br.diff_snapshots(old, old)["changed"] is False)

bulk = br.bulk_resolve(["서울특별시 종로구 청운동 1", "없는주소"])
check("대량 조회 부분 성공", bulk["total"] == 2 and bulk["success"] == 1)
check("변경 없으면 웹훅 안 보냄",
      br.notify_webhook("https://example.com/h", {"changed": False, "changes": []})["sent"] is False)
check("변경 있으면 웹훅 발송",
      br.notify_webhook("https://example.com/h",
                        {"changed": True, "changes": [{"항목": "세대수"}]},
                        opener=lambda r: 200)["status"] == 200)

passed = sum(1 for _, ok in checks if ok)
print(f"{passed}/{len(checks)} 통과")
sys.exit(0 if passed == len(checks) else 1)
