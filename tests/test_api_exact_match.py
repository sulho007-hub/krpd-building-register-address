"""주소 API 경로 단위시험: 실제 키 없이, 공식 응답 형태의 고정 자료로 정확 일치 선별 검증.

실제 키가 생기면 test_address_live.py 를 JUSO_CONFM_KEY 설정 후 다시 돌려 실측한다.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import address_resolver as ar

FIXTURE = [
    # 같은 도로 다른 건물번호 (걸러져야 함)
    {"roadAddr": "서울특별시 강남구 테헤란로 150 (역삼동)", "roadAddrPart1": "서울특별시 강남구 테헤란로 150",
     "jibunAddr": "서울특별시 강남구 역삼동 736", "bdMgtSn": "1168010100107360000000001",
     "lnbrMnnm": "736", "lnbrSlno": "0"},
    # 정확 일치
    {"roadAddr": "서울특별시 강남구 테헤란로 152 (역삼동)", "roadAddrPart1": "서울특별시 강남구 테헤란로 152",
     "jibunAddr": "서울특별시 강남구 역삼동 737", "bdMgtSn": "1168010100107370000000002",
     "lnbrMnnm": "737", "lnbrSlno": "0"},
]
ar._search_api = lambda keyword, key, count=20: FIXTURE
os.environ["JUSO_CONFM_KEY"] = "unit-test-key"
ar._cache.clear()
r = ar.resolve_address("서울특별시 강남구 테헤란로 152")
assert (r["sigungu_cd"], r["bjdong_cd"], r["bun"]) == ("11680", "10100", "737"), r
print("OK 도로명 정확 일치 선별:", r)

# 정확 일치가 없으면 조용히 넓히지 않고 오류
ar._cache.clear()
try:
    ar.resolve_address("서울특별시 강남구 테헤란로 999")
    raise AssertionError("오류가 나야 함")
except ar.ResolveError as e:
    assert e.code == "not_found", e.code
    print("OK 정확 일치 없음 -> not_found 오류")
print("통과 2/2")
