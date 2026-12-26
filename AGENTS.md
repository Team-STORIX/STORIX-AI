# STORIX-AI

STORIX 앱의 AI 작품 검색 서버. 사용자의 자연어 질문을 받아 작품 후보를 찾고, Claude 가 후보만 보고 최대 5개를 추천한다(RAG).
Claude Code · Codex 같은 AI 도구가 같이 읽는 규칙 원본이다. `CLAUDE.md` 는 이 파일을 불러오기만 한다.

## 먼저 지킬 것

- 공개 레포다. 작품 · UGC 데이터, 평가 세트 원본, 임베딩 결과, 비밀값, 서버 주소는 커밋하지 않는다. 데이터는 비공개 저장소(S3)에만 둔다
- 앱이 이 서버를 직접 부르지 않는다. STORIX-BE(Spring)만 내부망으로 부른다. 인증 · 사용 횟수 · 대화 저장은 Spring 몫이다
- 19금 · 미성년자 · 서재 제외 값은 Spring 이 넘긴 값만 쓴다. 프롬프트나 모델 출력으로 정책을 바꾸지 않는다
- 추천 작품은 `recommend_works` 도구로 작품 ID 만 받는다. 제목 · 표지 · 플랫폼은 Spring 이 DB 값으로 채운다
- 요청 · 응답 · SSE 이벤트 형식은 `schemas/` 가 원본이다. 바꾸면 STORIX-BE 와 같이 바꾼다
- 장르 · 작품 유형 · 연령가 · 플랫폼 값은 하드코딩하지 않는다. 기동 때 BE 에서 받은 `catalog`(`serving/core/catalog.py`)에서 가져온다. 도구 · 필터 enum 은 `catalog.names("genre")`, DB 에서 읽은 한글 값(`로판`)은 `catalog.resolve("genre", "로판")` → `ROFAN`. ES · 계약에는 이름만 넣는다. `tests/test_no_hardcoded_enums.py` 가 막는다
- 프롬프트 · 검색 로직을 바꾸면 평가 세트로 숫자를 비교하고 나아졌을 때만 배포한다
- 답변 · 주석 · 커밋 · PR 은 한국어로 쓴다. `develop` · `main` 에 직접 push 하지 않는다

## 자주 쓰는 명령

| 목적 | 명령 |
| --- | --- |
| 의존성 설치 | `uv sync` |
| 테스트 | `uv run pytest` |
| 계약 JSON Schema 다시 만들기 | `uv run python -m schemas.export` |
| 작품 덤프 받기 · 보기 | 스킬 `works-fetch` (`hub/scripts/works-fetch.sh` · `works-open.sh`). 데이터는 레포 밖 `~/storix-data` |
| 전체 색인 (벡터 없이) | `uv run python -m indexing.full_index --dump ~/storix-data/works/prod/<팩>/works.jsonl --es <ES 주소> --catalog-file <카탈로그 JSON>`. 새 인덱스를 채우고 건수가 맞을 때만 별칭 `works_ai` 를 옮긴다 |
| 모듈 구조 검사 | `uv run lint-imports` (규칙은 `pyproject.toml` 의 `[tool.importlinter]`) |
| 로컬 서버 | `cp .env.example .env` 후 토큰을 채우고 `uv run uvicorn serving.main:app --reload --port 8090` |
| 이미지 빌드 · 실행 | `docker build -t storix-ai .` → `docker run --env-file .env -p 8090:8090 storix-ai` |
| 평가 질문 돌리기 · 채점 | `uv run python -m eval.run …` → `uv run python -m eval.score …` (옵션은 [eval/README.md](eval/README.md)) |

- `/health` 만 열려 있고 `/internal/**` 는 `X-Internal-Token` 헤더가 맞아야 한다. API 문서 화면은 끈다
- 검색은 `STORIX_AI_ES_URL` 의 ES 별칭 `works_ai` 를 본다. 없으면 질문이 `SEARCH_UNAVAILABLE`. 로컬은 전체 색인으로 채운다. ES 테스트는 `STORIX_AI_TEST_ES_URL=http://localhost:9200 uv run pytest` (테스트가 `works_ai` 별칭이 있는 ES 는 건드리지 않고 건너뛴다)
- 기동 때 작품 enum 카탈로그를 `STORIX_AI_SPRING_BASE_URL` 의 BE 에서 받고, 못 받으면 뜨지 않는다. BE 없이 띄울 때는 `STORIX_AI_CATALOG_FILE=tests/fixtures/works_catalog.json`
- CI(`.github/workflows/ci.yml`)는 PR · push 마다 pytest · `lint-imports` 와 이미지 빌드 · `/health` 기동 확인을 한다. CD(`.github/workflows/cd.yml`)는 CI 가 통과한 push 에서 ECR 에 이미지를 올리고 서버 컨테이너를 바꾼다. develop → dev, main → prod (`secrets.PROD_INSTANCE_ID`). prod 는 처음 띄우기 전에 prod ES 에 전체 색인으로 `works_ai` 별칭을 만들어 둔다
- 로그는 JSON 한 줄씩 stdout (`serving/core/logs.py`). 로컬에서 읽기 편하게 하려면 `STORIX_AI_LOG_JSON=false`. 질문 원문 · 대화 글은 로그에 남기지 않는다

## 폴더

| 폴더 | 내용 |
| --- | --- |
| `serving/` | 검색 API. `core/`(공통) + 도메인 `chat/`(대화 한 턴) · `search/`(조건 · 후보) · `answer/`(답변 생성) · `indexing/`(증분 색인 API). 구조 · 파일 이름 규칙은 [serving/README.md](serving/README.md) |
| `indexing/` | 작품 전체 색인 스크립트 |
| `prompts/` | 답변 프롬프트 `system.md` · `user_turn.jinja` |
| `eval/` | 채점 스크립트. 평가 세트 원본은 커밋하지 않음 |
| `schemas/` | API · SSE · 색인 결과 · 채점 결과 형식 |
| `docs/` | 설계 문서와 결정 기록 |
| `hub/` | 서브모듈 STORIX-AI-Hub (비공개). 작품 덤프 받기 · 보기 스크립트를 여기서 부른다. 처음 `git submodule update --init hub` |

## 문서

| 문서 | 내용 |
| --- | --- |
| [docs/architecture/](docs/architecture/README.md) | 기술 구조. 전체 구조, 파이프라인 ①~⑦, 구성 요소, 인프라 제약 |
| └ [indexing.md](docs/architecture/indexing.md) | 임베딩, embed_text, 표지 라벨, ES 매핑 · 적재 |
| └ [serving.md](docs/architecture/serving.md) | FastAPI, 요청 흐름과 DB 커넥션, 내부 API, SSE, 답변 레이어, 대화 기억 |
| └ [api-contract.md](docs/architecture/api-contract.md) | 레포 구조, 앱 · Spring · AI 사이 API, 응답 형식, SSE 이벤트, 개발 순서, 평가 지표 |
| [docs/plan/](docs/plan/README.md) | 개발 계획. 단계별 범위, 기술 스택, 데이터, 기대 결과, 출시 · 배포 기준 |
| └ [onboarding.md](docs/plan/onboarding.md) | 첫 대화 온보딩과 챗봇 설정 |
| └ [mvp-data.md](docs/plan/mvp-data.md) | MVP 추천에 쓰는 작품 · 사용자 · 대화 데이터와 안 쓰는 데이터 |
| └ [roles.md](docs/plan/roles.md) | 작업 목록 · 담당 · 순서 |
| [docs/decisions/](docs/decisions) | 결정 기록 |
| [agents/conventions/git.md](agents/conventions/git.md) | 이슈 · 브랜치 · 커밋 · PR · 라벨 · 릴리스 |

새 문서는 기술 구조 · 개발 계획 중 맞는 쪽 아래에 두고, 상위 문서의 "하위 문서" 표와 하위 문서 첫 줄의 "상위 문서" 링크를 같이 고친다.

## 논의 중

| 항목 | 지금 상태 |
| --- | --- |
| 질문 · 작품 임베딩 모델 | Claude API 는 임베딩을 제공하지 않아 별도 모델이 필요. 후보 비교(AI-03a) 필요 |
| 사용 제한을 켤 비용 기준 | 비용 지표를 모은 뒤 결정 |
| 관심작품 · 취향의 MVP 사용 방식 | 관심작품은 "내 관심 작품이랑 비슷한" 질문에만 기준으로 씀. 그 밖의 순위 반영 · 취향은 안 정해짐 ([mvp-data.md](docs/plan/mvp-data.md)) |
