# serving

검색 API, 파이프라인 단계 ①~⑦, 답변 레이어, Claude 스트림 → SSE 변환. 설계는 [serving.md](../docs/architecture/serving.md)

| 파일 | 내용 |
| --- | --- |
| `main.py` | 앱 생성, `/health` |
| `config.py` | 환경변수 `STORIX_AI_*` 를 설정 클래스로 |
| `security.py` | `/internal/**` 서비스 토큰 확인 |
| `catalog.py` | 작품 enum 카탈로그. 기동 때 BE 에서 받아 `app.state.catalog` 에 둔다. enum 값은 여기서만 가져온다 |
| `logs.py` | JSON 한 줄 로그. 필드 이름 · level 값은 BE logback 과 같음(`@timestamp` · `message` · `logger_name` · `level` · `stack_trace` · `app=storix-ai`). 요청마다 `traceId`(`X-Trace-Id` 헤더) · `messageId` · `chatId` 붙이기 |
| `sse.py` | SearchEvent → SSE 프레임, heartbeat |
| `pipeline/state.py` | 단계 사이에 넘기는 `SearchState` (요청 · 조건 · 후보 · 모델 사용량), `Candidate` |
| `pipeline/conditions.py` | ① 조건 칸(`Conditions`), 출력 JSON Schema (catalog 로 만듦), 모델 출력 검증 |
| `pipeline/extract.py` | ① 조건 추출. Haiku structured outputs, 실패하면 빈 조건 |
| `pipeline/filters.py` | ② 필터: 19금 · 유형 · 장르 · 플랫폼 · 서재 · 보여 준 작품 · 빼는 소재 → ES filter · must_not |
| `pipeline/query.py` | ③ ES 쿼리 본문: 키워드 BM25 · 필터만 · 기준 작품(more_like_this) · 찾는 작품 맨 위 · 제목 찾기(정확히 → 구절 → 2글자 조각) |
| `search_es.py` | `CandidateFinder` 의 ES 구현 (별칭 `works_ai`). 연결 안 되면 `SEARCH_UNAVAILABLE` |
| `pipeline/search.py` | 제목 → 작품 ID, ②③ 필터 · 검색 (AI-07 자리). `CandidateFinder` 를 바꿔 끼운다 |
| `pipeline/answer.py` | ⑦ Sonnet 스트리밍 답변, `recommend_works` 검증, 후보 밖 작품 거르기 |
| `pipeline/prompt.py` | `prompts/` 의 시스템 프롬프트 · 질문 턴을 읽어 조립, `recommend_works` 도구 정의 |
| `pipeline/fixed_text.py` | 서버 고정 문구: 결과 없음 · 범위 밖 · 작품 없음 |
| `pipeline/run.py` | 순서 정의: extract → 제목 찾기 → search → answer. 범위 밖 · 작품 없음은 고정 문구로 끝냄 |

질문 하나가 끝나면(끊겨도) `search finished` 요약 로그 한 줄: 상태, 단계별 시간(`stageMs`: 조건 추출 · 제목 찾기 · 검색 · 답변 첫 글자 · 답변), 조건 enum 값 · 건수, 후보 · 추천 수, 모델 사용량. 질문 원문 · 키워드 글자는 남기지 않는다

단계 함수는 `state` 를 받아 자기 칸을 채워 돌려준다. 새 단계는 `pipeline/` 에 파일을 하나 만들고 `run.py` 순서에 끼운다
