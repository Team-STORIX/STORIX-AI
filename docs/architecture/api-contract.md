# 레포와 API 계약

> 상위 문서: [기술 구조](README.md) · 같은 묶음: [색인과 임베딩](indexing.md) · [서빙과 스트리밍](serving.md)

형식의 원본은 `schemas/` 다. 이 문서는 초안이고, 확정되면 `schemas/` 와 맞춘다.

## 1. 레포: STORIX-AI

- 서빙뿐 아니라 라벨링 · 임베딩 배치, 평가, 프롬프트까지 들어가서 BE 를 뺀 중립적인 이름 STORIX-AI 사용
- 프레임워크는 FastAPI (스트리밍, 비동기, Pydantic 스키마와 OpenAPI 자동 생성, LLM 생태계)

```
STORIX-AI/
├── indexing/
│   ├── labeling/      VLM 표지 라벨링
│   ├── image_embed/   SigLIP → image_vector
│   └── text_embed/    embed_text → text_vector
├── serving/           검색 API, 파이프라인 단계, 답변 레이어, SSE 변환
├── prompts/           프롬프트 (git 으로 버전 관리)
├── eval/              채점 스크립트 (평가 세트 원본은 커밋하지 않음)
└── schemas/           주고받는 형식 정의
```

- 영역별 담당은 README 첫 부분에 적고, serving · schemas · eval 처럼 형식에 영향을 주는 폴더는 CODEOWNERS 로 리뷰를 거치게 함

## 2. API

| 구분 | API | 설명 |
| --- | --- | --- |
| 앱 → Spring | `GET /api/v1/ai/chat` | 진입. 온보딩을 볼 차례면 멘트 · 선택지 · 19금 질문 노출 여부, 예시 질문 |
| 앱 → Spring | `GET /api/v1/ai/chat/messages?before=&size=` | 지난 대화 보기. 위로 스크롤하며 이어 불러옴 (UI 는 전부 보여 줌) |
| 앱 → Spring | `POST /api/v1/ai/chat/messages` | 질문 보내기. SSE 응답 |
| 앱 → Spring | `GET · PUT /api/v1/ai/chat/settings` | 챗봇 설정 (19금 추천 on/off · 작품 유형). 온보딩 ④ 도 이 API 로 저장 |
| Spring → AI | `POST /internal/search/stream` | 질문 · 대화 맥락 · 사용자 설정 전달, SSE 응답 |
| Spring → AI | `POST /internal/index/works` | 작품 증분 색인 · 삭제 |
| AI → Spring | `GET /internal/v1/ai/users/{userId}/context` | 취향 장르 · 해시태그, 서재 · 관심작품 ID |
| AI → Spring | `GET /internal/v1/ai/works/enum-catalog` | 작품 enum (이름 · 한글 · DB 저장 형태), 19금 연령가, 챗봇 설정 작품 유형. 기동 때 한 번 |

- 대화방은 사용자당 하나다. 앱은 대화방 ID 를 몰라도 되고, 대화방은 온보딩 저장이나 첫 질문 때 서버가 만든다
- 앱 API 는 `/api/v1/ai/` 아래에 둔다. 다른 AI 기능이 생기면 같은 곳에 붙인다
- 사용 횟수 제한은 MVP 에 없다. 응답에 남은 횟수도 넣지 않는다

## 3. SSE 이벤트

`progress` → `token` (여러 번) → `works` (최대 5개) → `done` / `error`

```
event: progress
data: {"step":"SEARCHING","message":"작품 찾는 중…"}

event: progress
data: {"step":"FOUND","message":"후보 12개 찾음"}

event: token
data: {"text":"은발 꼬마와 "}

event: token
data: {"text":"흑발 귀족 보호자가 나오는 육아물 위주로 골라 봤어요."}

event: works
data: {"recommendedWorks":[{"rank":1,"workId":123,"title":"…","thumbnailUrl":"…","platform":"카카오페이지","genre":"로판","matchedClues":[{"text":"은발 보라 눈 유아","source":"COVER"}]}],"pipelineVersion":"v1.0"}

event: done
data: {"messageId":31,"status":"OK"}
```

| 이벤트 | 앱에서 할 일 |
| --- | --- |
| progress | 진행 표시 ("작품 찾는 중…") |
| token | 말풍선에 글자 이어 붙이기 |
| works | 작품 카드 그리기 (배열 순서 = 추천 순위) |
| done | 입력창 다시 켜기 |
| error | 오류 화면 |

- `title` · `thumbnailUrl` · `platform` · `genre` 는 Spring 이 DB 값으로 채운다. AI 서버는 `workId` · 이유 · 단서만 보낸다
- 19금 작품(`AGE_18`) 규칙 (2026-11-22, 2026-12-22 기획 문서 "04 작품 추천 규칙 · 02 상황별 응답 문구" 에 맞춤)

| 단계 | 기준 | 누가 |
| --- | --- | --- |
| 후보에 넣을지 | 성인 인증(`policy.adultVerified`) + 19금 추천 켬(`policy.adultDefault`)일 때만. 질문에서 "19금 빼고" 라고 하면 그 질문은 뺀다. 질문에서 달라고 해도 설정을 넘지 않는다 | AI ① 조건 추출 → ② 필터 |
| 질문에서 19금을 직접 요청했는데 인증 전 | 검색 · 추천 없이 고정 문구 "성인 인증이 필요한 질문이에요. 프로필 설정 탭에서 성인 인증을 먼저 해 주세요." (`NO_RESULT`) | AI |
| 질문에서 19금을 직접 요청했는데 인증됨 + 추천 꺼짐 | 검색 · 추천 없이 고정 문구 "19금 작품 추천이 꺼져 있어요. 대화창 설정에서 켜면 추천받을 수 있어요." (`NO_RESULT`, 기획 제안 문구) | AI |
| 표지를 보여 줄지 | 성인 인증(`policy.adultVerified`)이면 보여 주고, 아니면 일반 검색과 같이 가린다(`thumbnailUrl=null` · `isBlinded=true`). 표지 단서(`COVER`)도 뺀다 | Spring. 질문 내용과 상관없이 |
| 표지를 풀어 달라는 요청 | 성인 인증 후 볼 수 있다고만 안내하고 표지를 말로 묘사하지 않는다 | AI 답변 |

- 상세 진입은 앱의 성인 인증이 막는다. 카드에는 `isAdultOnly` · `isBlinded` 를 같이 내려 일반 검색 카드와 같게 그린다
- 위 예시는 Spring → 앱 형식이다. AI → Spring 이벤트는 [schemas/events.py](../../schemas/events.py) 가 원본이고 차이는 아래와 같다

| 이벤트 | AI → Spring | Spring → 앱 |
| --- | --- | --- |
| works | `workId` · `reason` · `matchedClues` + 검증용 `candidateWorkIds` | `candidateWorkIds` 를 빼고 제목 · 표지 · 플랫폼 · 장르를 채움 |
| done | `status` · 모델별 토큰 `usage` · `elapsedMs` | `messageId` · `status`. 토큰 · 시간은 Spring 이 지표로 기록 |
| error | `code` (TIMEOUT · LLM_UNAVAILABLE · SEARCH_UNAVAILABLE · INVALID_REQUEST · INTERNAL) · `message` | 사용자용 문구로 바꿔 전달 |
- 스트림 시작 전 오류(토큰 401 · 형식 422 · 그 밖 500)는 SSE 가 아니라 HTTP 상태 + 같은 모양의 JSON `{code, message}` (422 는 `fields` 에 틀린 칸 이름만, 입력 값은 안 돌려줌). Spring 은 2xx 가 아니면 본문을 읽지 않고 INTERNAL 로 넘긴다 (`serving/core/errors.py`)
- `messageId` · `pipelineVersion` · `rank` 는 GA 이벤트와 서버 기록을 이어 붙이는 키

## 4. 최종 응답 (대화 기록 조회 형식)

스트리밍이 끝난 뒤의 최종 상태. 대화 기록 API 도 이 모양으로 돌려줌

```json
{
  "message": "은발 꼬마와 귀족 보호자가 나오는 육아물이에요.",
  "works": [
    { "workId": 123, "title": "…", "platform": "카카오페이지",
      "matchedClues": [{ "text": "은발 보라 눈 유아", "source": "COVER" }] }
  ],
  "status": "OK"
}
```

| status | 의미 | 화면 |
| --- | --- | --- |
| OK | 정상 답변. works 가 있으면 카드형 | 작품 추천 대화 (작품 있음) / text 대화 (작품 없음) |
| NO_RESULT | 조건에 맞는 작품 없음. 조건을 더 물어봄 | text 대화 |
| WORK_NOT_FOUND | 특정 작품을 찾는데 작품 DB 에 없음 | text 대화 + 작품 추가 요청 |
| OFF_TOPIC | 작품에 대한 질문이 아님 | text 대화 |
| ERROR | 오류 · 한도 초과 | 오류 |

- 앱이 모르는 status 를 받으면 text 대화로 보여 준다. 서버가 상태를 늘려도 앱 업데이트 없이 동작하게
- 작품 질문인지 · 특정 작품을 찾는 질문인지는 ① 조건 추출(AI-06)에서 같이 판단한다
- 앱이 받는 `done` 에도 `status` 를 넣어 화면을 고른다 (`{"messageId":31,"status":"OK"}`)
- `matchedClues.source` 는 단서가 어디서 왔는지 (COVER, DESCRIPTION, REVIEW 등). 기획서의 "일치 단서의 출처 표기 방식" 논의와 연결
- 온보딩 멘트와 선택 결과는 UI 대화 기록에 `type: ONBOARDING` 으로 남김 ([onboarding.md](../plan/onboarding.md))

## 5. 색인 결과 형식

| 구분 | 항목 |
| --- | --- |
| 입력 | work_id, 설명, 태그, 장르 (v2: 표지 URL) |
| 출력 | work_id, embed_text, text_vector, 모델 이름 · 버전 (v2: 라벨 JSON, image_vector) |

- 라벨 항목 정의와 embed_text 규칙도 여기에 문서로 둠
- 형식이 같으면 안에서 어떤 모델을 쓰든 서빙 쪽은 그대로 동작

### 증분 색인 `POST /internal/index/works`

작품 적재 · 수정 · 삭제 때 Spring 이 불러 검색 색인(별칭 `works_ai`)에 바로 반영한다. 형식 원본은 `schemas/index.py`.

| 구분 | 내용 |
| --- | --- |
| 요청 | `upserts` (작품 최대 500: workId · title · nicknames · authors · description · tags · genres · workType · platforms · adult), `deleteWorkIds` (최대 500). enum 값은 이름 (`ROFAN`) |
| 응답 200 | `{"indexed": 2, "deleted": 1, "failedWorkIds": [7]}` |
| 503 `SEARCH_UNAVAILABLE` | ES 연결 안 됨 · 별칭 없음. 아무것도 반영되지 않았을 수 있어 요청을 그대로 다시 보낸다 |
| 422 `INVALID_REQUEST` | 형식 틀림 · 500개 넘음 |

- 작품 ID 를 문서 ID 로 덮어쓴다. 수정도 작품 전체를 보낸다 (바뀐 칸만 보내지 않음)
- 같은 요청을 다시 보내도 결과가 같다. 원래 없던 작품을 지우면 지운 것으로 센다
- 장르 · 플랫폼이 catalog 에 없는 작품은 넣지 않고 `failedWorkIds` 로 돌려준다. ES 가 거절한 작품도 같다. Spring 은 이 작품만 다시 보내거나 로그로 남긴다
- 같은 요청에 넣을 작품과 지울 작품이 겹치면 지운다
- 전체 재색인 중(새 인덱스를 채우는 동안)에 들어온 증분은 지금 별칭이 가리키는 인덱스에만 들어간다. 별칭을 옮긴 뒤 따라잡기는 HUB-05

## 6. 개발 순서

```mermaid
flowchart LR
  A["API 계약 확정<br/>요청 · 응답 · SSE 이벤트"] --> B["mock API 공개<br/>고정 응답"]
  B --> FE["앱 화면 개발"]
  A --> S["서빙 구현<br/>작품 100개로 끝까지"]
  A --> I["색인 배치<br/>schemas 형식으로 출력"]
  I --> S
  S --> EV["평가 세트로 확인"]
  FE --> EV
```

- 계약 먼저, 양쪽 동시에: 계약을 확정하고 고정 응답을 돌려주는 mock API 를 먼저 열면, 앱은 서버를 기다리지 않고 화면을 끝까지 만들 수 있음
- 중간에 만나는 지점은 API 계약과 평가 세트뿐
- 작은 데이터(작품 100개)로 끝까지 도는 기본 버전을 먼저 완성하고, 그다음 전체로 늘림

## 7. 평가 · 채점 결과 형식

- "더 좋아졌다"는 말이 아니라 같은 평가 세트의 숫자로 판단
- 평가 세트: 질문 → 정답 작품. 예시 질문, 이상한 질문(작품 외 질문, 프롬프트 인젝션, 19금 처리)도 포함

| 지표 | 보는 것 |
| --- | --- |
| Recall@10 | 정답 작품이 후보 10개 안에 들었나 (검색) |
| MRR | 정답이 몇 번째에 나왔나 (검색) |
| 추천 Precision | 추천한 작품 중 맞는 비율 (답변) |
| 후보 밖 작품 비율 | 후보에 없는 작품을 말한 비율 (답변) |
| 라벨 정확도 | 표지 라벨이 실제와 맞나 (색인) |

- 바꿀 때마다 "무엇을 바꿨더니 몇 % 올랐다"를 표로 남김
- 실패한 답변은 원인(검색 누락, 라벨 오류, 프롬프트, 모델)별로 분류해 개선 순서를 정함
- 채점 스크립트(`eval/`)는 CLI 한 번으로 돌고 결과를 JSON 으로 낸다. PR 평가 · Hub 평가 게이트 · 출시 기준 측정이 같은 형식을 쓴다. 항목은 AI-02 에서 확정한다
- 출시 · 배포 기준은 [plan.md](../plan/README.md)

---

작성자 : 이수아

업데이트 날짜 : 2026-11-20
