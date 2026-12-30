# KRPD — 주소 한 줄로 건축물대장 조회

한국 주소 한 줄(도로명/지번)을 건축물대장 API가 요구하는
`sigunguCd`(5자리) + `bjdongCd`(5자리) + 지번으로 바꾸고, 이어서
국토교통부 건축HUB 건축물대장정보 서비스(공공데이터포털 데이터셋 15134735)
본조회까지 연결하는 작은 도구입니다. AI 에이전트(MCP)와 자동화가 쓰기 쉽게 만들었습니다.

> 정부 공식 서비스가 아닙니다. 국토교통부와 무관한 개인 오픈소스입니다.

## 지금 되는 것 (실측, 2026-12-31)

| 항목 | 결과 |
|---|---|
| 지번주소 → 법정동코드+지번 (오프라인 표 20,560건) | 10/10 성공 (100%) |
| 도로명주소 → 법정동코드 (키 없이, OpenStreetMap Nominatim) | 15/20 성공 (75%, 표본 2회). 번/지는 모름(`needs_bun`) |
| 도로명주소 → 번/지까지 | 주소 API 승인키(`JUSO_CONFM_KEY`) 설정 시 동작 |
| 건축물대장 본조회 10종 연결 | 구현 완료. 공공데이터포털 키(`DATA_GO_KR_KEY`) 필요, 데이터셋 15134735 자동승인. 키 없이 호출하면 실제 API가 401로 거절하는 것까지 확인 |
| 건물 요약 | 표제부 → 주용도·층수·면적·세대수·사용승인일 등 한국어 요약. 번/지 모르면 법정동 조회 후 도로명주소 대조 |
| 변경감지 | 스냅샷 저장·필드 단위 변화 추출 (`snapshot`/`diff_snapshots`) |
| MCP 서버 | JSON-RPC 규격 `initialize`·`tools/list`·`tools/call`, 도구 3종 |
| 키 게이트 | 무키·잘못된 키 401, 월 한도·분당 제한 초과 429, 요금제별 한도(free 1,000 / pro 20,000 / team 100,000콜) — 시험 10/10 통과 |

주의: 건축HUB API는 `_type=json` 지정 시 빈 응답이 온다는 실측 보고가 있어
XML 기본값으로 요청해 파싱합니다.

## 아직 안 되는 것 (정직하게)

- 도로명주소의 번/지는 주소 API 승인키 없이는 못 구합니다. Nominatim은
  건물번호가 지도에 없는 주소(실측 5/20)를 변환하지 못하고, 그 경우
  조용히 넓게 검색하지 않고 오류로 돌려줍니다.
- 본조회 실제 데이터 응답은 서비스키가 있어야 실측할 수 있습니다.
  파싱·요약·대조는 고정 자료 시험으로 검증했습니다.
- 호스팅된 무료 엔드포인트는 아직 없습니다. 아래처럼 직접 띄워 쓰세요.
- 위반건축물 정보는 이 API에 없습니다.

## 실행

```bash
python3 fetch_codes.py                 # 법정동코드 표 내려받기 (최초 1회, 로그인 불필요)
python3 address_resolver.py "경기도 안양시 만안구 안양동 841-22"
python3 address_resolver.py "서울특별시 강남구 테헤란로 152"   # 키 없이 법정동까지
DATA_GO_KR_KEY=<공공데이터포털 키> python3 building_register.py "서울특별시 종로구 청운동 1"
PORT=8787 python3 server.py            # /healthz 공개, /mcp·/v1/* 키 필수
```

예시 출력:

```json
{"sigungu_cd": "41171", "bjdong_cd": "10100", "bun": "841", "ji": "22",
 "jibun_addr": "경기도 안양시 만안구 안양동 841-22", "source": "offline_bjd_table"}
```

## 시험

```bash
python3 tests/test_address_live.py       # 주소 20건 성공률 실측 (도로명 10·지번 10)
python3 tests/test_key_gate.py           # 키 게이트 10건
python3 tests/test_api_exact_match.py    # 주소 API 정확 일치 단위시험
python3 tests/test_building_register.py  # 본조회 파싱·요약·변경감지 10건
python3 tests/test_mcp_and_road.py       # MCP 규격·도로명 폴백 13건
```

## 가격·피드백

- 요금제 설계와 원가 근거: [PRICING.md](PRICING.md)
- 수요 근거와 아직 없는 증거: [EVIDENCE.md](EVIDENCE.md)
- 써 보시고 막힌 곳은 이슈로 알려 주세요. 특히 "이 다음 데이터셋이 더 아프다"는 의견을 환영합니다.

## 라이선스

코드 MIT. 데이터 출처: 행정표준코드관리시스템 법정동코드,
국토교통부 건축HUB 건축물대장정보 서비스(공공데이터포털 15134735),
도로명 폴백은 © OpenStreetMap contributors (Nominatim 이용 정책 준수:
초당 1회, 출처 표시, 캐시).
