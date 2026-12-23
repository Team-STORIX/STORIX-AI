# serving

검색 API. 질문 하나를 받아 조건 추출 → 검색 → 답변을 SSE 로 내보낸다. 설계는 [serving.md](../docs/architecture/serving.md)

## 구조

도메인으로 나누고, 바깥 연결 구현은 각 도메인의 `client/` 에 둔다.

```
serving/
├── main.py              앱 조립: 기동 때 구현체(ES · Claude)를 만들어 app.state 에 두고 라우터를 붙인다
├── core/                도메인과 상관없는 공통: config · logs · security · errors · catalog(BE enum)
├── chat/                대화 한 턴: 질문 받기 → search → answer → SSE
├── search/              검색 조건 만들기 · 후보 찾기 (①②③)
│   └── client/          ES · Claude(Haiku) 구현
├── answer/              후보를 보고 답변 생성 (⑦)
│   └── client/          Claude(Sonnet) 구현
└── indexing/            작품 증분 색인 · 삭제 (Spring 이 작품 적재 · 수정 · 삭제 때 부름)
    └── client/          ES 구현
```

import 방향은 `main → chat · indexing → answer → search → core`. 아래는 위를 모르고, chat 과 indexing 은 서로 모른다. 도메인 로직은 `client/` 를 import 하지 않고 인터페이스(Protocol)만 쓰며, 구현체는 `main.py` · 각 도메인의 `dependencies.py` 가 넣어 준다. `uv run lint-imports` (CI) 가 막는다 (`pyproject.toml` 의 `[tool.importlinter]`).

v2 에서 요약 API 가 생기면 `serving/summary/` 처럼 도메인을 더한다.

## 파일 이름 규칙

역할이 정해진 파일은 같은 이름을 쓴다. 어느 도메인인지는 폴더가 말한다. 클래스 이름에는 역할을 붙인다 (`ClaudeAnswerer`, `EsCandidateFinder`).

| 파일 | 역할 |
| --- | --- |
| `api.py` | 라우트 (HTTP 입구) |
| `dependencies.py` | FastAPI 의존성 함수. 구현체를 꺼내 넘긴다 |
| `service.py` | 도메인의 입구 로직 |
| `models.py` | 내부 데이터 타입 (dataclass · enum). 로직 없음 |
| `policy.py` | 정책 판단 (무엇을 넣고 빼는지). 정책 설명은 이 파일에만 두고 다른 파일은 가리키기만 |
| `ports.py` | 인터페이스(Protocol). 구현은 `client/` |
| `exceptions.py` | 도메인 예외 |
| `prompt.py` | 모델에 보내는 글 만들기 |
| `client/<대상>_client.py` · `client/claude_<역할>.py` · `client/fallback.py` | 바깥 연결 구현 (ES · Claude), 연결이 없을 때 빈 구현 |
| 단계 이름 (`extract.py` · `filters.py` · `query.py` …) | 파이프라인 단계 하나 |

## 파일

| 파일 | 내용 |
| --- | --- |
| `main.py` | 앱 생성, `/health` · `/internal/ping`, 구현체 만들기(lifespan), 라우터(대화 · 증분 색인) 등록 |
| `core/config.py` | 환경변수 `STORIX_AI_*` 를 설정 클래스로 |
| `core/security.py` | `/internal/**` 서비스 토큰 확인 |
| `core/errors.py` | 스트림 시작 전 오류(401 · 404 · 422 · 500)를 `{code, message}` 한 모양으로. 422 는 틀린 칸 이름만(입력 값 안 돌려줌). 요청 들어오자마자 `X-Trace-Id` 를 로그 문맥에 붙임 |
| `core/catalog.py` | 작품 enum 카탈로그. 기동 때 BE 에서 받아 `app.state.catalog` 에 둔다. enum 값은 여기서만 가져온다 |
| `core/logs.py` | JSON 한 줄 로그. 필드 이름 · level 값은 BE logback 과 같음(`@timestamp` · `message` · `logger_name` · `level` · `stack_trace` · `app=storix-ai`). 요청마다 `traceId`(`X-Trace-Id` 헤더) · `messageId` · `chatId` 붙이기 |
| `chat/api.py` | `POST /internal/search/stream` |
| `chat/dependencies.py` | 조건 추출기 · 후보 찾기 · 답변기 구현체를 꺼내 주는 의존성 함수, Anthropic 클라이언트 |
| `chat/service.py` | `handle_question`: 질문 하나의 순서. 조건 추출 → 제목 찾기 → 후보 찾기 → 답변. 범위 밖 · 작품 없음 · 결과 없음은 고정 문구로 끝냄. 끝나면 요약 로그 |
| `chat/sse.py` | SearchEvent → SSE 프레임, heartbeat |
| `chat/fixed_text.py` | 서버 고정 문구: 결과 없음 · 범위 밖 · 작품 없음 |
| `chat/summary_log.py` | 질문 하나가 끝날 때 요약 로그 필드(`summary_fields`), 단계 시간 재기(`timed`) |
| `search/models.py` | `SearchState` (요청 · 조건 · 후보 · 모델 사용량), `Candidate`, `Conditions`, `Adult`, `ExtractResult` |
| `search/ports.py` | 인터페이스 `ConditionExtractor` · `CandidateFinder` · `Catalog` |
| `search/exceptions.py` | `SearchUnavailable` |
| `search/prompt.py` | ① 조건 추출 시스템 프롬프트(규칙 + catalog 이름 목록) · user 메시지(최근 대화 + 질문) |
| `search/conditions.py` | ① 출력 JSON Schema (catalog 로 만듦), 모델 출력 검증(`parse_conditions`) |
| `search/extract.py` | ① `extract` 단계 |
| `search/policy.py` | **추천 정책 원본**: 19금(인증 전이면 항상 제외 · 요청이 막혔는지 · 19금만 요청했는지) · 작품 유형 우선순위 · 빼는 작품(서재 · 보여 준 · 기준). 정책 표는 이 파일 docstring |
| `search/candidates.py` | 제목 → 작품 ID(`resolve_titles`), ②③ 후보 찾기(`find_candidates`) |
| `search/filters.py` | ② policy.py 결과 · 조건을 ES filter · must_not 으로 |
| `search/query.py` | ③ ES 쿼리 본문: 키워드 BM25 · 필터만 · 기준 작품(more_like_this) · 찾는 작품 맨 위 · 제목 찾기(정확히 → 구절 → 2글자 조각) |
| `search/client/es_client.py` | `CandidateFinder` 의 ES 구현 (별칭 `works_ai`). 연결 안 되면 `SEARCH_UNAVAILABLE` |
| `search/client/claude_extractor.py` | `ConditionExtractor` 의 Claude(Haiku) 구현. structured outputs. 실패는 표(`CALL_FAILURES`)대로 로그만 남기고 빈 조건 |
| `search/client/fallback.py` | 빈 구현: `NotReadyCandidateFinder`(ES 주소 없음 → 항상 `SEARCH_UNAVAILABLE`), `NoConditionExtractor`(조건 추출 없이) |
| `answer/models.py` | 답변기가 넘기는 조각 `TextDelta`(글 한 조각) · `AnswerDone`(고른 작품 · 거절 여부 · 사용량) |
| `answer/ports.py` | 인터페이스 `Answerer` |
| `answer/service.py` | 후보 밖 · 중복 거르고 순위 다시 매기기(`to_recommended`) |
| `answer/prompt.py` | `prompts/` 의 시스템 프롬프트 · 질문 턴을 읽어 조립, `recommend_works` 도구 정의 |
| `answer/client/claude_answerer.py` | `Answerer` 의 Claude(Sonnet) 구현. 스트리밍, `recommend_works` 입력 검증 |
| `indexing/api.py` | `POST /internal/index/works`. ES 가 안 되면 503 `SEARCH_UNAVAILABLE` |
| `indexing/dependencies.py` | 색인기 · catalog 를 꺼내 주는 의존성 함수 |
| `indexing/service.py` | `index_works`: catalog 에 없는 장르 · 플랫폼 거르기, 같은 작품 중복 · 넣기와 지우기 겹침 정리, 실패 작품 모으기 |
| `indexing/ports.py` | 인터페이스 `WorkIndexer` · `Catalog` |
| `indexing/exceptions.py` | `IndexUnavailable` |
| `indexing/client/es_client.py` | `WorkIndexer` 의 ES 구현. 별칭 `works_ai` 가 있을 때만 쓰고(없으면 ES 가 보통 인덱스를 만들어 버려서), 없던 작품 삭제는 성공으로 |
| `indexing/client/fallback.py` | 빈 구현 `NotReadyWorkIndexer` (ES 주소 없음 → 항상 503) |

질문 하나가 끝나면(끊겨도) `search finished` 요약 로그 한 줄: 상태, 단계별 시간(`stageMs`: 조건 추출 · 제목 찾기 · 검색 · 답변 첫 글자 · 답변), 조건 enum 값 · 건수, 후보 · 추천 수, 모델 사용량. 질문 원문 · 키워드 글자는 남기지 않는다

단계 함수는 `state` 를 받아 자기 칸을 채워 돌려준다. 새 단계는 맞는 도메인에 파일을 하나 만들고 `chat/service.py` 순서에 끼운다. 바깥 연결이 필요하면 도메인에 인터페이스(Protocol)를 두고 구현은 그 도메인의 `client/` 에
