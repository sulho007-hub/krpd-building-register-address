# 변경 기록

## 1.1.0 (2026-12-31)
- 도로명주소 키 없이 법정동 변환 (OpenStreetMap Nominatim 폴백, 실측 7/10)
  - 다른 지역 같은 이름 동 오채택 방지, 건물번호 불일치 시 채택 안 함
- 건축물대장 본조회 10종 연결 (`building_register.py`)
  - XML 응답 파싱 (`_type=json` 빈 응답 함정 회피), 건물 요약, 도로명 대조
  - 변경감지 스냅샷·필드 단위 변화 추출
- MCP JSON-RPC 규격 서버 (도구 3종), `/v1/resolve`·`/v1/building`·`/v1/query`
- 키 게이트 요금제별 한도 (free/pro/team)
- 시험 26건 추가, CI, 이슈 템플릿, PRICING/EVIDENCE 문서

## 1.0.0 (2026-12-31)
- 지번주소 오프라인 변환 (10/10), 주소 API 정확 일치, 키 게이트 (10/10)
