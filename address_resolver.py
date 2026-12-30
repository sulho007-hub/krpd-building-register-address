"""주소 한 줄 -> 법정동코드(sigunguCd+bjdongCd) + 지번 변환.

경로 2개:
1. 실제 승인키(JUSO_CONFM_KEY)가 있으면 행정안전부 주소 검색 API.
   도로명·지번 모두 변환. 후보 중 입력과 정확히 일치하는 것만 채택.
   공식 샘플 키(TESTJUSOGOKR)는 키워드와 무관한 고정 샘플만 돌려주므로 쓰지 않는다.
2. 키가 없으면 공식 법정동코드 전체자료 표(data/bjd_codes.tsv.gz)로
   지번주소를 오프라인 변환. 도로명주소는 동·지번을 알 수 없어
   need_juso_key 오류로 돌려준다 (조용히 넓게 검색하지 않음).

외부 의존성 0 (표준 라이브러리만).
"""
import gzip
import json
import os
import re
import urllib.parse
import urllib.request

API_URL = "https://business.juso.go.kr/addrlink/addrLinkApi.do"
DATA = os.path.join(os.path.dirname(__file__), "data", "bjd_codes.tsv.gz")


class ResolveError(Exception):
    def __init__(self, code, message, candidates=None):
        super().__init__(message)
        self.code = code
        self.candidates = candidates or []


_cache = {}
_table = None


def _load_table():
    """법정동명 전체(예: '서울특별시 종로구 청운동') -> 코드10. 동 단위만."""
    global _table
    if _table is None:
        _table = {}
        with gzip.open(DATA, "rt", encoding="utf-8") as f:
            for line in f:
                code, name, _ = line.rstrip("\n").split("\t")
                if code[5:] != "00000":  # 읍면동·리 단위
                    _table[name] = code
    return _table


def _norm(s):
    return " ".join(str(s).split())


def _resolve_offline(address):
    """지번주소: '... 청운동 1' / '... 안양동 841-22' / '... OO리 123-4'"""
    m = re.search(r"^(.*?)\s+(?:산\s*)?(\d+)(?:-(\d+))?\s*(?:번지)?$", address)
    if not m:
        return None
    head, bun, ji = _norm(m.group(1)), m.group(2), m.group(3) or "0"
    table = _load_table()
    # 입력 앞부분과 가장 길게 일치하는 법정동명 찾기
    best = None
    for name, code in table.items():
        if head == name or head.endswith(" " + name) or name.endswith(" " + head):
            if best is None or len(name) > len(best[0]):
                best = (name, code)
    if best is None:
        # 시도 생략형: '종로구 청운동 1' 처럼 뒤쪽만 일치하는 경우
        cands = [(n, c) for n, c in table.items() if n.endswith(" " + head)]
        if len(cands) == 1:
            best = cands[0]
        elif len(cands) > 1:
            raise ResolveError("ambiguous", "같은 이름의 법정동이 여러 곳입니다",
                               [{"jibun_addr": n, "sigungu_cd": c[:5], "bjdong_cd": c[5:]}
                                for n, c in cands[:5]])
    if best is None:
        return None
    name, code = best
    return {"sigungu_cd": code[:5], "bjdong_cd": code[5:], "bun": bun, "ji": ji,
            "road_addr": None, "jibun_addr": f"{name} {bun}" + (f"-{ji}" if ji != "0" else ""),
            "bd_mgt_sn": None, "source": "offline_bjd_table"}


def _search_api(keyword, key, count=20):
    params = {"confmKey": key, "currentPage": "1", "countPerPage": str(count),
              "keyword": keyword, "resultType": "json"}
    url = API_URL + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "krpd-address-resolver/1.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    results = data.get("results") or {}
    common = results.get("common") or {}
    if str(common.get("errorCode")) != "0":
        raise ResolveError("api_error",
                           f"주소 API 오류 {common.get('errorCode')}: {common.get('errorMessage')}")
    return results.get("juso") or []


def _exact_rows(address, rows):
    """입력 주소와 도로명/지번이 정확히 일치하는 후보만 남긴다."""
    a = _norm(address)
    exact = []
    for r in rows:
        road = _norm((r.get("roadAddrPart1") or r.get("roadAddr") or "").split("(")[0])
        jibun = _norm(r.get("jibunAddr") or "")
        # 지번주소는 건물명이 붙을 수 있어 앞부분 일치도 허용
        if a == road or a == jibun or jibun.startswith(a + " "):
            exact.append(r)
    return exact


def _resolve_api(address, key):
    rows = [r for r in _search_api(address, key) if (r.get("bdMgtSn") or "").strip()]
    rows = _exact_rows(address, rows)
    if not rows:
        raise ResolveError("not_found", f"주소 변환 실패(정확 일치 없음): {address}")
    keys = {}
    for r in rows:
        bd = r["bdMgtSn"].strip()
        k = (bd[:10], (r.get("lnbrMnnm") or "").strip(), (r.get("lnbrSlno") or "").strip())
        keys.setdefault(k, r)
    if len(keys) > 1:
        raise ResolveError("ambiguous", "후보가 여러 법정동으로 갈립니다",
                           [{"road_addr": r.get("roadAddr"), "jibun_addr": r.get("jibunAddr"),
                             "sigungu_cd": k[0][:5], "bjdong_cd": k[0][5:],
                             "bun": k[1], "ji": k[2]} for k, r in list(keys.items())[:5]])
    (code10, bun, ji), row = next(iter(keys.items()))
    return {"sigungu_cd": code10[:5], "bjdong_cd": code10[5:], "bun": bun, "ji": ji,
            "road_addr": row.get("roadAddr"), "jibun_addr": row.get("jibunAddr"),
            "bd_mgt_sn": row["bdMgtSn"].strip(), "source": "juso_api"}


def resolve_address(address):
    address = _norm(address)
    if not address:
        raise ResolveError("empty", "주소가 비어 있습니다")
    if address in _cache:
        return dict(_cache[address])
    key = os.environ.get("JUSO_CONFM_KEY")
    if key:
        out = _resolve_api(address, key)
    else:
        out = _resolve_offline(address)
        if out is None:
            raise ResolveError(
                "need_juso_key",
                "도로명주소는 실제 주소 API 승인키(JUSO_CONFM_KEY)가 있어야 변환됩니다. "
                "지번주소로 넣거나 키를 설정해 주세요")
    _cache[address] = out
    return dict(out)


if __name__ == "__main__":
    import sys
    print(json.dumps(resolve_address(" ".join(sys.argv[1:])), ensure_ascii=False, indent=2))
