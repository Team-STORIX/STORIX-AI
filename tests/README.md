# tests

`serving/` 도메인 구조를 따라 나눈다. `uv run pytest` 가 전부 돈다 (설정은 `pyproject.toml` 의 `[tool.pytest.ini_options]`).

| 폴더 | 대상 |
| --- | --- |
| `test_app.py` | 앱 조립: `/health`, 토큰, API 문서 닫힘, 검색 API 연결 |
| `test_no_hardcoded_enums.py` | 레포 전체에서 enum 값 하드코딩 막기 |
| `core/` | 카탈로그 · 로그 · 전역 예외 처리 |
| `chat/` | 질문 한 턴 흐름(`handle_question`) · SSE |
| `search/` | 조건 추출 · 후보 찾기 · 필터 · ES 쿼리와 ES 구현 |
| `answer/` | 답변 프롬프트 · Claude 답변 구현 |
| `indexing/` | 색인 매핑 · 전체 색인 |
| `schemas/` | 계약 JSON Schema 가 코드와 같은지 |
| `fixtures/` | 테스트 데이터 (작품 enum 카탈로그) |

- 공통 fixture · `CATALOG_FILE` 은 `conftest.py`
- 테스트 파일 이름은 폴더가 달라도 겹치지 않게 짓는다 (`__init__.py` 없이 모듈 이름이 파일 이름이라서)
- ES 가 필요한 테스트는 `STORIX_AI_TEST_ES_URL` 이 있을 때만 돈다
