"""건축물대장 본조회 연결 (국토교통부 건축HUB 건축물대장정보 서비스).

공공데이터포털 데이터셋 15134735, 자동승인. 서비스키는 환경변수
DATA_GO_KR_KEY (또는 BUILDING_HUB_KEY). 키가 없으면 need_data_key 오류.

주소 한 줄 -> resolve_address -> 표제부 조회 -> 건물 요약.
도로명 변환에서 번/지를 모르는 경우(needs_bun)에는 법정동 단위로
조회한 뒤 도로명주소(newPlatPlc)가 입력과 일치하는 건물만 남긴다.

변경감지(유료 가치): snapshot()으로 요약을 저장해 두고
diff_snapshots()로 필드 단위 변화를 뽑는다.
"""
import hashlib
import json
import os
import urllib.parse
import urllib.request

from address_resolver import resolve_address

BASE_URL = "https://apis.data.go.kr/1613000/BldRgstHubService"

OPERATIONS = {
    "basis": ("getBrBasisOulnInfo", "기본개요"),
    "recap_title": ("getBrRecapTitleInfo", "총괄표제부"),
    "title": ("getBrTitleInfo", "표제부"),
    "floor": ("getBrFlrOulnInfo", "층별개요"),
    "attached_jibun": ("getBrAtchJibunInfo", "부속지번"),
    "expos_area": ("getBrExposPubuseAreaInfo", "전유공용면적"),
    "septic": ("getBrWclfInfo", "오수정화시설"),
    "house_price": ("getBrHsprcInfo", "주택가격"),
    "expos": ("getBrExposInfo", "전유부"),
    "jijigu": ("getBrJijiguInfo", "지역지구구역"),
}


class BuildingError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _service_key():
    key = os.environ.get("DATA_GO_KR_KEY") or os.environ.get("BUILDING_HUB_KEY")
    if not key:
        raise BuildingError(
            "need_data_key",
            "건축물대장 본조회에는 공공데이터포털 서비스키(DATA_GO_KR_KEY)가 "
            "필요합니다. 데이터셋 15134735 활용신청은 자동승인입니다")
    return key


def build_params(resolved, num_rows=100, page=1, start_date=None, end_date=None):
    params = {"sigunguCd": resolved["sigungu_cd"], "bjdongCd": resolved["bjdong_cd"],
              "platGbCd": resolved.get("plat_gb_cd") or "0",
              "numOfRows": str(num_rows), "pageNo": str(page)}  # _type=json은 빈 응답 실측 보고가 있어 XML 기본값 사용
    if resolved.get("bun"):
        params["bun"] = str(resolved["bun"]).zfill(4)
        params["ji"] = str(resolved.get("ji") or "0").zfill(4)
    if start_date:
        params["startDate"] = start_date
    if end_date:
        params["endDate"] = end_date
    return params


def parse_items(payload):
    """건축HUB JSON 응답 -> (items, total_count). 오류 응답은 예외."""
    if isinstance(payload, (bytes, str)):
        text = payload.decode("utf-8", "replace") if isinstance(payload, bytes) else payload
        if text.lstrip().startswith("<"):
            return _parse_xml(text)
        payload = json.loads(text)
    err = payload.get("OpenAPI_ServiceResponse") or {}
    if err:
        head = err.get("cmmMsgHeader") or {}
        raise BuildingError("api_error",
                            f"건축HUB 오류 {head.get('returnReasonCode')}: "
                            f"{head.get('returnAuthMsg') or head.get('errMsg')}")
    body = ((payload.get("response") or {}).get("body")) or {}
    header = ((payload.get("response") or {}).get("header")) or {}
    if str(header.get("resultCode")) not in ("00", "0", "None"):
        raise BuildingError("api_error",
                            f"건축HUB 오류 {header.get('resultCode')}: {header.get('resultMsg')}")
    items = (body.get("items") or {}).get("item") or []
    if isinstance(items, dict):
        items = [items]
    return items, int(body.get("totalCount") or len(items))


def _parse_xml(text):
    """건축HUB XML 응답 -> (items, total)."""
    import xml.etree.ElementTree as ET
    root = ET.fromstring(text)
    def find(tag):
        for el in root.iter():
            if el.tag.rsplit("}", 1)[-1] == tag:
                return el
        return None
    err = find("returnAuthMsg") or find("errMsg")
    code = find("resultCode")
    if err is not None and find("items") is None:
        rc = find("returnReasonCode")
        raise BuildingError("api_error",
                            f"건축HUB 오류 {rc.text if rc is not None else ''}: {err.text}")
    if code is not None and code.text not in ("00", "0"):
        msg = find("resultMsg")
        raise BuildingError("api_error",
                            f"건축HUB 오류 {code.text}: {msg.text if msg is not None else ''}")
    items = []
    items_el = find("items")
    if items_el is not None:
        for item in items_el:
            items.append({child.tag.rsplit("}", 1)[-1]: (child.text or "").strip()
                          for child in item})
    total_el = find("totalCount")
    return items, int(total_el.text) if total_el is not None and total_el.text else len(items)


def query(operation, resolved, opener=None, **kwargs):
    """operation: OPERATIONS 키 또는 원본 오퍼레이션명."""
    op = OPERATIONS.get(operation, (operation, operation))[0]
    params = build_params(resolved, **kwargs)
    params["serviceKey"] = _service_key()
    url = f"{BASE_URL}/{op}?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "krpd-building-register/1.1"})
    open_fn = opener or (lambda r: urllib.request.urlopen(r, timeout=20).read())
    try:
        raw = open_fn(req)
    except urllib.error.HTTPError as e:  # 키 오류 등도 본문에 사유가 있음
        raw = e.read()
    items, total = parse_items(raw)
    return {"operation": op, "total_count": total, "items": items}


def _num(v):
    try:
        f = float(v)
        return int(f) if f == int(f) else f
    except (TypeError, ValueError):
        return v or None


def summarize_title(item):
    """표제부 1건 -> 사람이 읽는 건물 요약."""
    return {
        "건물명": item.get("bldNm") or None,
        "지번주소": item.get("platPlc"),
        "도로명주소": item.get("newPlatPlc"),
        "주용도": item.get("mainPurpsCdNm"),
        "기타용도": item.get("etcPurps") or None,
        "구조": item.get("strctCdNm"),
        "지상층수": _num(item.get("grndFlrCnt")),
        "지하층수": _num(item.get("ugrndFlrCnt")),
        "세대수": _num(item.get("hhldCnt")),
        "가구수": _num(item.get("fmlyCnt")),
        "대지면적_m2": _num(item.get("platArea")),
        "건축면적_m2": _num(item.get("archArea")),
        "연면적_m2": _num(item.get("totArea")),
        "건폐율_pct": _num(item.get("bcRat")),
        "용적률_pct": _num(item.get("vlRat")),
        "주차대수": sum(_num(item.get(k)) or 0 for k in
                        ("indrMechUtcnt", "oudrMechUtcnt", "indrAutoUtcnt", "oudrAutoUtcnt")),
        "사용승인일": item.get("useAprDay") or None,
        "대장종류": item.get("regstrKindCdNm"),
        "관리건축물대장PK": item.get("mgmBldrgstPk"),
    }


def _road_matches(item, road_addr):
    new = " ".join(str(item.get("newPlatPlc") or "").split())
    want = " ".join(str(road_addr or "").split())
    return bool(want) and (new == want or new.startswith(want + " ") or want in new)


def building_summary_by_address(address, opener=None):
    """주소 한 줄 -> 건물 요약 목록. 번/지 모르면 도로명주소 대조로 좁힘."""
    resolved = resolve_address(address)
    result = query("title", resolved, opener=opener)
    items = result["items"]
    if resolved.get("needs_bun"):
        matched = [i for i in items if _road_matches(i, resolved.get("road_addr"))]
        if matched:
            items = matched
    return {"resolved": resolved, "total_count": result["total_count"],
            "buildings": [summarize_title(i) for i in items]}


# --- 변경감지 ---------------------------------------------------------------
def snapshot(summary):
    """요약 -> 비교용 스냅샷 (해시 포함)."""
    buildings = summary.get("buildings", summary) if isinstance(summary, dict) else summary
    blob = json.dumps(buildings, ensure_ascii=False, sort_keys=True)
    return {"hash": hashlib.sha256(blob.encode()).hexdigest(), "buildings": buildings}


def diff_snapshots(old, new):
    """두 스냅샷의 필드 단위 변화. 건물은 관리PK(없으면 지번주소)로 맞춤."""
    def key(b):
        return b.get("관리건축물대장PK") or b.get("지번주소") or ""
    old_map = {key(b): b for b in old.get("buildings", [])}
    new_map = {key(b): b for b in new.get("buildings", [])}
    changes = []
    for k in sorted(set(old_map) | set(new_map)):
        if k not in old_map:
            changes.append({"건물": k, "종류": "추가"})
        elif k not in new_map:
            changes.append({"건물": k, "종류": "삭제"})
        else:
            for field in sorted(set(old_map[k]) | set(new_map[k])):
                if old_map[k].get(field) != new_map[k].get(field):
                    changes.append({"건물": k, "종류": "변경", "항목": field,
                                    "이전": old_map[k].get(field),
                                    "이후": new_map[k].get(field)})
    return {"changed": bool(changes), "changes": changes}


if __name__ == "__main__":
    import sys
    print(json.dumps(building_summary_by_address(" ".join(sys.argv[1:])),
                     ensure_ascii=False, indent=2))


def bulk_resolve(addresses):
    """주소 목록 일괄 변환. 실패 건은 오류로 표시하고 계속 진행."""
    from address_resolver import ResolveError
    out = []
    for addr in addresses:
        try:
            out.append({"address": addr, "ok": True, "resolved": resolve_address(addr)})
        except ResolveError as e:
            out.append({"address": addr, "ok": False, "error": e.code, "message": str(e)})
    return {"total": len(out), "success": sum(1 for r in out if r["ok"]), "rows": out}


def notify_webhook(url, diff, opener=None):
    """변경감지 결과를 사용자 웹훅으로 POST. 변화 없으면 보내지 않음."""
    if not diff.get("changed"):
        return {"sent": False, "reason": "no_change"}
    body = json.dumps({"event": "building_register_changed", "diff": diff},
                      ensure_ascii=False).encode()
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"Content-Type": "application/json",
                                          "User-Agent": "krpd-building-register/1.1"})
    open_fn = opener or (lambda r: urllib.request.urlopen(r, timeout=15).status)
    return {"sent": True, "status": open_fn(req)}
