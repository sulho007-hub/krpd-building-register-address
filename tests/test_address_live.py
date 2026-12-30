"""주소 20건(도로명 10·지번 10) 변환 성공률 실측. 공식 주소 API 실제 호출."""
import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from address_resolver import ResolveError, resolve_address

ROAD = [
    "서울특별시 강남구 테헤란로 152",
    "서울특별시 중구 세종대로 110",
    "서울특별시 마포구 월드컵북로 396",
    "부산광역시 해운대구 해운대로 570",
    "인천광역시 연수구 컨벤시아대로 165",
    "경기도 안양시 동안구 시민대로 235",
    "경기도 성남시 분당구 판교역로 166",
    "대전광역시 유성구 대학로 99",
    "광주광역시 북구 용봉로 77",
    "대구광역시 중구 국채보상로 648",
]
JIBUN = [
    "서울특별시 종로구 청운동 1",
    "서울특별시 강남구 역삼동 737",
    "서울특별시 마포구 합정동 370",
    "부산광역시 부산진구 부전동 573",
    "인천광역시 남동구 구월동 1138",
    "경기도 안양시 만안구 안양동 841-22",
    "경기도 수원시 팔달구 인계동 1111",
    "대전광역시 서구 둔산동 1420",
    "울산광역시 남구 삼산동 1405",
    "제주특별자치도 제주시 연동 312-1",
]
# 알려진 정답 대조 (초안 예시: 종로구 청운동 1 -> 11110/10100)
KNOWN = {"서울특별시 종로구 청운동 1": ("11110", "10100", "1")}

rows, ok = [], 0
for kind, addrs in (("도로명", ROAD), ("지번", JIBUN)):
    for a in addrs:
        t0 = time.time()
        try:
            r = resolve_address(a)
            # 지번은 번지까지, 도로명(키 없음)은 법정동까지가 성공 기준.
            # 도로명 번지까지는 주소 API 승인키가 있어야 한다 (needs_bun 표시).
            good = len(r["sigungu_cd"]) == 5 and len(r["bjdong_cd"]) == 5 and \
                (bool(r["bun"]) or r.get("needs_bun"))
            if a in KNOWN:
                good = good and (r["sigungu_cd"], r["bjdong_cd"], r["bun"]) == KNOWN[a]
            ok += good
            rows.append({"kind": kind, "input": a, "ok": bool(good),
                         "code": r["sigungu_cd"] + r["bjdong_cd"],
                         "bun": r["bun"], "ji": r["ji"], "needs_bun": r.get("needs_bun"),
                         "source": r.get("source"),
                         "jibun_addr": r["jibun_addr"],
                         "ms": round((time.time() - t0) * 1000)})
        except ResolveError as e:
            rows.append({"kind": kind, "input": a, "ok": False,
                         "error": e.code, "message": str(e),
                         "candidates": len(e.candidates),
                         "ms": round((time.time() - t0) * 1000)})
        pass

summary = {"total": len(rows), "success": ok,
           "success_rate_pct": round(ok / len(rows) * 100, 1), "rows": rows}
out = os.path.join(os.path.dirname(__file__), "address_live_result.json")
with open(out, "w", encoding="utf-8") as f:
    json.dump(summary, f, ensure_ascii=False, indent=2)
for r in rows:
    print(r["kind"], "OK " if r["ok"] else "FAIL", r["input"], "->",
          r.get("code", r.get("error")), r.get("bun", ""), f'{r["ms"]}ms')
print(f"성공 {ok}/{len(rows)} = {summary['success_rate_pct']}%  결과: {out}")
