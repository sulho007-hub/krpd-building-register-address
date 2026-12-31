"""주소 한 줄 -> 법정동코드(sigunguCd+bjdongCd) + 지번 변환.

경로 3개 (우선순위 순):
1. 실제 승인키(JUSO_CONFM_KEY)가 있으면 행정안전부 주소 검색 API.
   도로명·지번 모두 변환. 후보 중 입력과 정확히 일치하는 것만 채택.
   공식 샘플 키(TESTJUSOGOKR)는 키워드와 무관한 고정 샘플만 돌려주므로 쓰지 않는다.
2. 키가 없으면 공식 법정동코드 전체자료 표(data/bjd_codes.tsv.gz)로
   지번주소를 오프라인 변환.
3. 도로명주소인데 키가 없으면 OpenStreetMap Nominatim(무료·키 없음,
   초당 1회 제한·출처 표시 의무)으로 법정동을 찾는다. 이 경로는
   번/지를 알 수 없어 bun=None, needs_bun=True 로 돌려준다.
   건축물대장 본조회는 bun 없이도 법정동 단위 조회 후 도로명주소
   (newPlatPlc) 대조로 좁힐 수 있다 (building_register.py 참고).
   끄려면 KRPD_NOMINATIM=0.

외부 의존성 0 (표준 라이브러리만).
"""
import gzip
import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request

API_URL = "https://business.juso.go.kr/addrlink/addrLinkApi.do"
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
DATA = os.path.join(os.path.dirname(__file__), "data", "bjd_codes.tsv.gz")
USER_AGENT = "krpd-address-resolver/1.1 (github.com/sulho007-hub/krpd-building-register-address)"


class ResolveError(Exception):
    def __init__(self, code, message, candidates=None):
        super().__init__(message)
        self.code = code
        self.candidates = candidates or []


_cache = {}
_table = None        # 법정동명 전체 -> 코드10
_suffix_index = None  # 마지막 토큰(동/리/가) -> [(전체명, 코드10)]


def _load_table():
    global _table, _suffix_index
    if _table is None:
        _table, _suffix_index = {}, {}
        with gzip.open(DATA, "rt", encoding="utf-8") as f:
            for line in f:
                code, name, _ = line.rstrip("\n").split("\t")
                if code[5:] != "00000":  # 읍면동·리 단위
                    _table[name] = code
                    _suffix_index.setdefault(name.rsplit(" ", 1)[-1], []).append((name, code))
    return _table


def _norm(s):
    return " ".join(str(s).split())


def _lookup_dong(head):
    """법정동명(전체 또는 뒤쪽 일부)으로 (전체명, 코드10) 찾기. 갈리면 예외."""
    table = _load_table()
    if head in table:
        return head, table[head]
    last = head.rsplit(" ", 1)[-1]
    cands = [(n, c) for n, c in _suffix_index.get(last, [])
             if head == n or head.endswith(" " + n) or n.endswith(" " + head)]
    if not cands:
        return None
    cands.sort(key=lambda x: -len(x[0]))
    if len(cands) > 1 and len(cands[0][0]) == len(cands[1][0]) and cands[0][1] != cands[1][1]:
        raise ResolveError("ambiguous", "같은 이름의 법정동이 여러 곳입니다",
                           [{"jibun_addr": n, "sigungu_cd": c[:5], "bjdong_cd": c[5:]}
                            for n, c in cands[:5]])
    return cands[0]


def _resolve_offline(address):
    """지번주소: '... 청운동 1' / '... 안양동 841-22' / '... OO리 산 123-4'"""
    m = re.search(r"^(.*?)\s+(산\s*)?(\d+)(?:-(\d+))?\s*(?:번지)?$", address)
    if not m:
        return None
    head, san, bun, ji = _norm(m.group(1)), bool(m.group(2)), m.group(3), m.group(4) or "0"
    found = _lookup_dong(head)
    if found is None:
        return None
    name, code = found
    return {"sigungu_cd": code[:5], "bjdong_cd": code[5:], "bun": bun, "ji": ji,
            "plat_gb_cd": "1" if san else "0",
            "road_addr": None,
            "jibun_addr": f"{name} {'산 ' if san else ''}{bun}" + (f"-{ji}" if ji != "0" else ""),
            "bd_mgt_sn": None, "needs_bun": False, "source": "offline_bjd_table"}


def _search_api(keyword, key, count=20):
    params = {"confmKey": key, "currentPage": "1", "countPerPage": str(count),
              "keyword": keyword, "resultType": "json"}
    url = API_URL + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    results = data.get("results") or {}
    common = results.get("common") or {}
    if str(common.get("errorCode")) != "0":
        raise ResolveError("api_error",
                           f"주소 API 오류 {common.get('errorCode')}: {common.get('errorMessage')}")
    return results.get("juso") or []


_SIDO_ALIAS = {"광주광역시": "전남광주통합특별시", "전라남도": "전남광주통합특별시"}


def _norm_addr(s):
    """정확 일치 비교용 정규화. 시도 명칭 변경(광주·전남 통합) 전후 표기를 같게 본다."""
    s = _norm(s)
    for old, new in _SIDO_ALIAS.items():
        if s.startswith(old + " "):
            return new + s[len(old):]
    return s


def _exact_rows(address, rows):
    """입력 주소와 도로명/지번이 정확히 일치하는 후보만 남긴다."""
    a = _norm_addr(address)
    exact = []
    for r in rows:
        road = _norm_addr((r.get("roadAddrPart1") or r.get("roadAddr") or "").split("(")[0])
        jibun = _norm_addr(r.get("jibunAddr") or "")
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
            "plat_gb_cd": "0", "road_addr": row.get("roadAddr"),
            "jibun_addr": row.get("jibunAddr"),
            "bd_mgt_sn": row["bdMgtSn"].strip(), "needs_bun": False, "source": "juso_api"}


# --- Nominatim 무료 폴백 (도로명 -> 법정동) ---------------------------------
_nominatim_lock = threading.Lock()
_nominatim_last = [0.0]


def _nominatim_search(address):
    """초당 1회 제한을 지키며 호출. 정책: 출처 표시, 캐시, 자동완성 금지."""
    with _nominatim_lock:
        wait = 1.05 - (time.time() - _nominatim_last[0])
        if wait > 0:
            time.sleep(wait)
        _nominatim_last[0] = time.time()
    params = {"q": address, "format": "jsonv2", "addressdetails": "1",
              "limit": "5", "countrycodes": "kr", "accept-language": "ko"}
    url = NOMINATIM_URL + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _dong_candidates(addr):
    """Nominatim address에서 법정동 후보 이름들. 행정동(역삼1동)은 숫자 제거형도."""
    names = []
    for field in ("quarter", "neighbourhood", "suburb", "village", "hamlet"):
        v = (addr.get(field) or "").strip()
        if not v:
            continue
        names.append(v)
        stripped = re.sub(r"(\D)\d+(동|리)$", r"\1\2", v)  # 역삼1동 -> 역삼동
        if stripped != v:
            names.append(stripped)
        if not re.search(r"(동|리|가)$", v):
            names.append(v + "동")  # 평촌 -> 평촌동
    return names


def _resolve_nominatim(address, search=None):
    """도로명주소 -> 법정동코드 (번/지 없음). 도로명·건물번호 정확 일치만 채택."""
    m = re.search(r"^(.*?)\s+(\S+(?:로|길))\s+(\d+)(?:-(\d+))?\s*$", address)
    if not m:
        return None
    road_name, road_no = m.group(2), m.group(3)
    rows = (search or _nominatim_search)(address)
    for row in rows:
        addr = row.get("address") or {}
        house = str(addr.get("house_number") or "").split(",")[0].strip()
        if addr.get("road") != road_name or house.split("-")[0] != road_no:
            continue  # 다른 건물/도로면 채택하지 않음
        region = " ".join(x for x in (addr.get("province") or addr.get("state"),
                                      addr.get("city"), addr.get("borough"),
                                      addr.get("county")) if x)
        region_tokens = [t for t in region.split() if t]
        for dong in _dong_candidates(addr):
            for head in (f"{region} {dong}".strip(), dong):
                try:
                    found = _lookup_dong(_norm(head))
                except ResolveError:
                    found = None
                # 다른 지역의 같은 이름 동(안양 부림동 vs 창원 부림동) 오채택 방지:
                # 찾은 법정동 전체명에 시/구 토큰이 하나라도 있어야 한다
                if found and region_tokens and not any(
                        t in found[0].split() for t in region_tokens):
                    found = None
                if found:
                    name, code = found
                    return {"sigungu_cd": code[:5], "bjdong_cd": code[5:],
                            "bun": None, "ji": None, "plat_gb_cd": "0",
                            "road_addr": address, "jibun_addr": name,
                            "bd_mgt_sn": None, "needs_bun": True,
                            "source": "nominatim_osm",
                            "attribution": "Data © OpenStreetMap contributors"}
    return None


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
        if out is None and os.environ.get("KRPD_NOMINATIM", "1") != "0":
            out = _resolve_nominatim(address)
        if out is None:
            raise ResolveError(
                "need_juso_key",
                "변환하지 못했습니다. 지번주소로 넣거나 주소 API 승인키"
                "(JUSO_CONFM_KEY)를 설정해 주세요")
    _cache[address] = out
    return dict(out)


if __name__ == "__main__":
    import sys
    print(json.dumps(resolve_address(" ".join(sys.argv[1:])), ensure_ascii=False, indent=2))
