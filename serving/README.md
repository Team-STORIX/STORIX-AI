# serving

검색 API, 파이프라인 단계 ①~⑦, 답변 레이어, Claude 스트림 → SSE 변환. 설계는 [serving.md](../docs/architecture/serving.md)

도메인 먼저, 그 안에서 계층으로 나눈다 (STORIX-BE 의 `domain/<도메인>/{controller,usecase,...}` 와 같은 순서). 지금 도메인은 `search` 하나. v2 에서 요약 · 증분 색인 API 가 생기면 `serving/<도메인>/` 을 더한다.

```
serving/
├── main.py              앱 조립: 기동 때 구현체(ES · Claude)를 만들어 app.state 에 두고 라우터를 붙인다
├── core/                도메인과 상관없는 공통 (설정 · 로그 · 보안 · BE 카탈로그)
└── search/              검색 도메인 (질문 → 추천)
    ├── api/             HTTP 입구 (Controller)
    ├── client/          바깥 연결 구현 (ES · Claude). service 의 인터페이스를 구현한다
    └── service/         단계 로직 · 인터페이스. 바깥 라이브러리를 직접 부르지 않는다
```

import 방향은 `api → client → service`, 모두 `core` 를 쓸 수 있고 `core` 는 도메인을 모른다. `uv run lint-imports` (CI) 가 막는다 (`pyproject.toml` 의 `[tool.importlinter]`).

| 파일 | 내용 |
| --- | --- |
| `main.py` | 앱 생성, `/health` · `/internal/ping`, 구현체 만들기(lifespan), 라우터 등록 |
| `core/config.py` | 환경변수 `STORIX_AI_*` 를 설정 클래스로 |
| `core/security.py` | `/internal/**` 서비스 토큰 확인 |
| `core/catalog.py` | 작품 enum 카탈로그. 기동 때 BE 에서 받아 `app.state.catalog` 에 둔다. enum 값은 여기서만 가져온다 |
| `core/logs.py` | JSON 한 줄 로그. 필드 이름 · level 값은 BE logback 과 같음(`@timestamp` · `message` · `logger_name` · `level` · `stack_trace` · `app=storix-ai`). 요청마다 `traceId`(`X-Trace-Id` 헤더) · `messageId` · `chatId` 붙이기 |
| `search/api/router.py` | `POST /internal/search/stream`. 의존성 함수로 구현체를 꺼내 `handle_question` 에 넘긴다 |
| `search/api/sse.py` | SearchEvent → SSE 프레임, heartbeat |
| `search/service/usecase.py` | `handle_question`: 질문 하나의 순서. 조건 추출 → 제목 찾기 → 후보 찾기 → 답변. 범위 밖 · 작품 없음 · 결과 없음은 고정 문구로 끝냄. 끝나면 요약 로그 |
| `search/service/state.py` | 단계 사이에 넘기는 `SearchState` (요청 · 조건 · 후보 · 모델 사용량), `Candidate` |
| `search/service/conditions.py` | ① 조건 칸(`Conditions`), 출력 JSON Schema (catalog 로 만듦), 모델 출력 검증 |
| `search/service/extract.py` | ① 조건 추출: 프롬프트 만들기, `extract` 단계, 인터페이스 `ConditionExtractor` |
| `search/service/candidates.py` | 제목 → 작품 ID(`resolve_titles`), ②③ 후보 찾기(`find_candidates`), 19금 포함 여부, 인터페이스 `CandidateFinder` |
| `search/service/filters.py` | ② 필터: 19금 · 유형 · 장르 · 플랫폼 · 서재 · 보여 준 작품 · 빼는 소재 → ES filter · must_not |
| `search/service/query.py` | ③ ES 쿼리 본문: 키워드 BM25 · 필터만 · 기준 작품(more_like_this) · 찾는 작품 맨 위 · 제목 찾기(정확히 → 구절 → 2글자 조각) |
| `search/service/answer.py` | ⑦ 인터페이스 `Answerer`, 스트림 조각(`TextDelta` · `AnswerDone`), 후보 밖 · 중복 거르기(`to_recommended`) |
| `search/service/prompt.py` | `prompts/` 의 시스템 프롬프트 · 질문 턴을 읽어 조립, `recommend_works` 도구 정의 |
| `search/service/fixed_text.py` | 서버 고정 문구: 결과 없음 · 범위 밖 · 작품 없음 |
| `search/client/es.py` | `CandidateFinder` 의 ES 구현 (별칭 `works_ai`). 연결 안 되면 `SEARCH_UNAVAILABLE` |
| `search/client/claude_extractor.py` | `ConditionExtractor` 의 Claude(Haiku) 구현. structured outputs, 실패하면 빈 조건 |
| `search/client/claude_answerer.py` | `Answerer` 의 Claude(Sonnet) 구현. 스트리밍, `recommend_works` 입력 검증 |

질문 하나가 끝나면(끊겨도) `search finished` 요약 로그 한 줄: 상태, 단계별 시간(`stageMs`: 조건 추출 · 제목 찾기 · 검색 · 답변 첫 글자 · 답변), 조건 enum 값 · 건수, 후보 · 추천 수, 모델 사용량. 질문 원문 · 키워드 글자는 남기지 않는다

단계 함수는 `state` 를 받아 자기 칸을 채워 돌려준다. 새 단계는 `search/service/` 에 파일을 하나 만들고 `usecase.py` 순서에 끼운다. 바깥 연결이 필요하면 service 에 인터페이스(Protocol)를 두고 구현은 `search/client/` 에
