"""주소 한 줄 -> 지역코드 -> (키 있으면) 건물 요약."""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from address_resolver import resolve_address

for addr in ["경기도 안양시 만안구 안양동 841-22", "서울특별시 강남구 테헤란로 152"]:
    print(addr)
    print(json.dumps(resolve_address(addr), ensure_ascii=False, indent=2))

if os.environ.get("DATA_GO_KR_KEY"):
    from building_register import building_summary_by_address
    print(json.dumps(building_summary_by_address("서울특별시 종로구 청운동 1"),
                     ensure_ascii=False, indent=2))
else:
    print("DATA_GO_KR_KEY가 없어 건물 요약은 건너뜁니다 (데이터셋 15134735 자동승인)")
