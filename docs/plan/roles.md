# 역할 분담 · 작업 순서

> 상위 문서: [개발 계획](README.md) · 같은 묶음: [첫 대화 온보딩 · 챗봇 설정](onboarding.md) · [추천에 쓰이는 MVP 데이터](mvp-data.md)

- 이수아: STORIX-BE 전부, STORIX-AI 의 세팅 · 계약 · 스트리밍 · 하네스, ES 매핑 · 색인 · 조건 추출 · 필터 · 검색(①②③), STORIX-AI-Hub 인프라
- 이채연: 임베딩 모델 · embed_text 규칙, 답변 규칙 · 프롬프트, 평가 세트 · 채점
- 둘이 만나는 지점은 `schemas/` 계약, 임베딩 모델(벡터 차원) · embed_text 규칙, 채점 결과 형식

## 1. 작업 목록

단계: 0단계 준비 · 1단계 MVP · 2단계 v2 · 3단계. 진행: ✅ 끝남 · 🟡 일부. PR 은 STORIX-AI 는 `#번호`, STORIX-BE-2.0 은 `BE#번호`

### STORIX-BE (담당 이수아, 코드는 STORIX-BE-2.0 레포)

| No | 작업 | 단계 | 먼저 필요한 것 | 진행 |
| --- | --- | --- | --- | --- |
| BE-01 | `aichat` 도메인 등록 (`domains.yaml`), 대화방 · 메시지 · 챗봇 설정 엔티티 · 마이그레이션 | 1단계 | - | ✅ [BE#452](https://github.com/Team-STORIX/STORIX-BE-2.0/pull/452) |
| BE-02 | 진입 API: 온보딩 노출 여부 · 멘트 · 선택지, 예시 질문. 대화방은 사용자당 하나라 생성 API 없음 | 1단계 | BE-01 | ✅ [BE#454](https://github.com/Team-STORIX/STORIX-BE-2.0/pull/454) |
| BE-03 | 질문 보내기: FastAPI SSE 받아서 앱으로 전달 | 1단계 | AI-02 | ✅ [BE#438](https://github.com/Team-STORIX/STORIX-BE-2.0/pull/438) · [BE#454](https://github.com/Team-STORIX/STORIX-BE-2.0/pull/454) · [BE#460](https://github.com/Team-STORIX/STORIX-BE-2.0/pull/460) |
| BE-04 | 지난 대화 조회 | 1단계 | BE-01 | ✅ [BE#454](https://github.com/Team-STORIX/STORIX-BE-2.0/pull/454) |
| BE-05 | 챗봇 설정 조회 · 저장 (19금 · 작품 유형 · 온보딩 버전) | 1단계 | BE-01 | ✅ [BE#454](https://github.com/Team-STORIX/STORIX-BE-2.0/pull/454) |
| BE-06 | 예시 질문 (진입 API 응답에 포함) | 1단계 | - | ✅ [BE#454](https://github.com/Team-STORIX/STORIX-BE-2.0/pull/454) |
| BE-07 | 추천 작품 ID 가 후보 안에 있는지, 카드 정보 DB 값으로 채우기 | 1단계 | AI-02 | ✅ [BE#454](https://github.com/Team-STORIX/STORIX-BE-2.0/pull/454) · [BE#460](https://github.com/Team-STORIX/STORIX-BE-2.0/pull/460) |
| BE-08 | 19금: 설정 + 성인 인증을 매 질문 확인, 서재 작품 ID 전달 | 1단계 | BE-05 | ✅ [BE#454](https://github.com/Team-STORIX/STORIX-BE-2.0/pull/454) · [BE#460](https://github.com/Team-STORIX/STORIX-BE-2.0/pull/460) |
| BE-09 | AI 서버용 사용자 맥락 내부 API (취향 · 서재 · 관심작품), 서비스 토큰, 외부 차단 | 1단계 | - | ✅ [BE#456](https://github.com/Team-STORIX/STORIX-BE-2.0/pull/456) |
| BE-10 | 작품 적재 · 수정 · 삭제 때 STORIX-AI 증분 색인 호출 | 1단계 | AI-05 | ✅ [BE#512](https://github.com/Team-STORIX/STORIX-BE-2.0/pull/512) · ES 쓰기 권한 [BE#514](https://github.com/Team-STORIX/STORIX-BE-2.0/pull/514), dev 확인. prod 는 AI 서버가 생기면 켬 |
| BE-11 | 스트리밍 동안 커넥션 안 잡기, 끝난 뒤 대화 저장 · 실패 처리 | 1단계 | BE-03 | ✅ [BE#454](https://github.com/Team-STORIX/STORIX-BE-2.0/pull/454) |
| BE-12 | 고정 응답 SSE mock API (앱 선개발용) | 0단계 | AI-02 | ✅ [BE#438](https://github.com/Team-STORIX/STORIX-BE-2.0/pull/438) · [BE#454](https://github.com/Team-STORIX/STORIX-BE-2.0/pull/454) |
| BE-13 | 응답 시간 · 토큰 · 비용 지표, 사용 횟수 제한 자리 | 1단계 | BE-03 | ✅ [BE#460](https://github.com/Team-STORIX/STORIX-BE-2.0/pull/460) · [BE#464](https://github.com/Team-STORIX/STORIX-BE-2.0/pull/464) |
| BE-14 | 재색인용 작품 데이터 · 공개 UGC 를 비공개 S3 로 내보내기 | 2단계 | HUB-01 | |

### STORIX-AI

| No | 작업 | 단계 | 담당 | 먼저 필요한 것 | 진행 |
| --- | --- | --- | --- | --- | --- |
| AI-01a | 레포 · FastAPI 뼈대 · 설정 · `/health` · 로컬 실행 방법 | 0단계 | 이수아 | - | ✅ [#8](https://github.com/Team-STORIX/STORIX-AI/pull/8) |
| AI-01b | Docker 이미지 · CI · 서버 내부 네트워크 배포 | 0단계 | 이수아 | AI-01a | ✅ [#10](https://github.com/Team-STORIX/STORIX-AI/pull/10) · [#12](https://github.com/Team-STORIX/STORIX-AI/pull/12) · [BE#450](https://github.com/Team-STORIX/STORIX-BE-2.0/pull/450) |
| AI-01c | 개발 하네스: AGENTS.md · 작업 규칙 · 테스트, `prompts/` · `serving/` 바뀐 PR 마다 평가 세트 일부 자동 실행 · PR 코멘트. 채점은 EV-03 호출 | 1단계 | 이수아 | AI-01b · EV-03 | |
| AI-02 | `schemas/` 요청 · 응답 · SSE · 색인 결과 · 채점 결과 형식. 채점 형식은 이채연과 같이 | 0단계 | 이수아 | - | ✅ [#2](https://github.com/Team-STORIX/STORIX-AI/pull/2) · [#4](https://github.com/Team-STORIX/STORIX-AI/pull/4) · [#24](https://github.com/Team-STORIX/STORIX-AI/pull/24) 19금 정책값 나누기 |
| AI-03a | 임베딩 모델 후보 2~3개 비교 (한국어 품질 · 메모리 · 속도) | 0단계 | 이채연 | EV-01a | 🟡 [#73](https://github.com/Team-STORIX/STORIX-AI/pull/73) 비교 스크립트, 결과는 #72 |
| AI-03b | 임베딩 모델 경량화 (양자화 · ONNX 등), 서버 메모리 · 속도 측정. 서버 4GB 안에서 질문 임베딩 | 1단계 | 이채연 | AI-03a | |
| AI-04a | `works_ai` ES 매핑. 1차: 필터 필드(값은 enum 이름, 이름은 AI-02 와 맞춤) · nori 텍스트 필드. 2차: 벡터 필드 추가 (차원 · 유사도는 임베딩 모델이 정함) | 1단계 | 이수아 | 2차만 AI-03a | ✅ 1차 [#44](https://github.com/Team-STORIX/STORIX-AI/pull/44) |
| AI-04b | 작품 DB → embed_text 규칙 (설명 · 태그 · 장르 조합) | 1단계 | 이채연 | AI-03a | |
| AI-04c | 전체 색인 스크립트. 1차: 작품 덤프 → 텍스트 · 필터 필드 적재 (벡터 없이). 2차: embed_text → 벡터 적재. 덤프의 한글 enum 은 `catalog.resolve` 로 이름으로 | 1단계 | 이수아 | AI-04a (2차는 AI-03a · 04b) | ✅ 1차 [#51](https://github.com/Team-STORIX/STORIX-AI/pull/51), dev 색인 |
| AI-05 | 증분 색인 · 삭제 API (`/internal/index/works`). 색인 로직은 AI-04c 함수 호출 | 1단계 | 이수아 | AI-04c | ✅ [#96](https://github.com/Team-STORIX/STORIX-AI/pull/96) |
| AI-06 | ① 조건 추출: Haiku structured outputs 로 작품 유형 · 장르 · 플랫폼 · 범위 밖 · 특정 작품 여부. 범위 밖은 `OFF_TOPIC`, 말한 작품이 DB 에 없으면 `WORK_NOT_FOUND` 와 고정 문구. enum 은 `catalog` 에서 | 1단계 | 이수아 | AI-02 | ✅ [#46](https://github.com/Team-STORIX/STORIX-AI/pull/46) · [#59](https://github.com/Team-STORIX/STORIX-AI/pull/59). 속도 [#60](https://github.com/Team-STORIX/STORIX-AI/issues/60) |
| AI-07a | ② 필터 (19금 · 유형 · 플랫폼 · 서재). 19금은 질문 조건 먼저, 없으면 Spring 이 넘긴 설정값. 서재는 Spring 값만 | 1단계 | 이수아 | AI-04a | ✅ [#49](https://github.com/Team-STORIX/STORIX-AI/pull/49) |
| AI-07b | ③ 검색 쿼리. 1차: 키워드(BM25) + 필터. 2차: 벡터(kNN) + RRF 로 하이브리드. 결과 `Candidate` 에 ES 의 platforms 채움 | 1단계 | 이수아 | AI-04c | ✅ 1차 [#55](https://github.com/Team-STORIX/STORIX-AI/pull/55), dev 에서 질문 → 추천 확인 |
| AI-08a | ⑦ Sonnet 스트리밍 호출, 도구 입력 조각 모으기 · 파싱, 끊김 · 타임아웃 처리 | 1단계 | 이수아 | AI-02 | ✅ [#16](https://github.com/Team-STORIX/STORIX-AI/pull/16) |
| AI-08b | ⑦ 5개 고르는 규칙, `recommend_works` 도구 스키마(작품 ID · 추천 이유 · 일치 단서), 답변 품질. 스키마는 같이, 규칙 · 품질은 이채연 | 1단계 | 이채연 · 이수아 | AI-07b · AI-09a | ✅ [#16](https://github.com/Team-STORIX/STORIX-AI/pull/16) 도구 스키마, [#64](https://github.com/Team-STORIX/STORIX-AI/pull/64) · [#67](https://github.com/Team-STORIX/STORIX-AI/pull/67) · [#88](https://github.com/Team-STORIX/STORIX-AI/pull/88) 규칙 · 답변 |
| AI-08c | 기획 문서(AI 작품 검색 도입 01~05)에 추천 정책 맞추기: 19금 · 서재(찾기 · 추천) · 작품 유형 · 관심 작품 · 선호 작품 · 부적절 입력 · 고정 문구 | 1단계 | 이수아 | AI-08b | ✅ [#86](https://github.com/Team-STORIX/STORIX-AI/pull/86) · [#88](https://github.com/Team-STORIX/STORIX-AI/pull/88) · [#90](https://github.com/Team-STORIX/STORIX-AI/pull/90) · [#93](https://github.com/Team-STORIX/STORIX-AI/pull/93) · [#94](https://github.com/Team-STORIX/STORIX-AI/pull/94) · [#96](https://github.com/Team-STORIX/STORIX-AI/pull/96) · [#102](https://github.com/Team-STORIX/STORIX-AI/pull/102) |
| AI-09a | 프롬프트 `system.md` · `examples.md` · `user_turn.jinja`, ~해요체 | 0단계 | 이채연 | - | ✅ [#75](https://github.com/Team-STORIX/STORIX-AI/pull/75) system.md · user_turn.jinja (예시는 평가와 같이) |
| AI-09b | 범위 밖 · 결과 없음 · 오류 고정 문구 (기획과 같이) | 0단계 | 이채연 | - | ✅ [#75](https://github.com/Team-STORIX/STORIX-AI/pull/75) |
| AI-10 | Claude 스트림 → STORIX SSE 변환, heartbeat · 오류 처리 | 1단계 | 이수아 | AI-02 | ✅ [#16](https://github.com/Team-STORIX/STORIX-AI/pull/16) |
| AI-11a | 최근 25개 대화 · 보여 준 작품 · 사용자 조건 저장과 전달 | 1단계 | 이수아 | BE-01 | ✅ [BE#460](https://github.com/Team-STORIX/STORIX-BE-2.0/pull/460) |
| AI-11b | 전달받은 맥락을 프롬프트 · 검색 조건에 반영 | 1단계 | 이채연 | AI-11a · AI-08b | ✅ [#65](https://github.com/Team-STORIX/STORIX-AI/pull/65) · [#66](https://github.com/Team-STORIX/STORIX-AI/pull/66) |
| AI-12 | ④⑤ 작품 ID 로 후보 묶기, 재순위 + 인기 점수 (인기 데이터는 BE 제공) | 2단계 | 이채연 | EV-04a | |
| AI-13 | ⑥ 단서 출처 표시, 스포일러 거르기 | 2단계 | 이채연 | AI-15 | |
| AI-14a | 표지 라벨 설계: 항목 · JSON 형식 · embed_text 규칙 · 품질 기준. 이채연 공동 검토 | 2단계 | 이수아 | - | |
| AI-14b | 로컬 VLM 선정 · 라벨링 프롬프트 · 1,000개 먼저 → 전체. AI-14a 형식대로면 모델 선택은 자유 | 2단계 | 이채연 | AI-14a | |
| AI-15 | UGC 색인 (리뷰 → 피드 → 토픽룸), 쪼개는 단위 · 삭제 · 비공개 반영. 데이터 내보내기 · 삭제 이벤트는 이수아 | 2단계 | 이채연 | ES 메모리 확인 | |
| AI-16a | 대화 요약 저장 위치 · 보관 기간 · 삭제 | 2단계 | 이수아 | 실사용 데이터 | |
| AI-16b | 요약 프롬프트 · 요약 품질 | 2단계 | 이채연 | AI-16a | |
| AI-17 | SigLIP 이미지 벡터, 비슷한 그림체 검색 | 3단계 | 이채연 | AI-14b | |
| AI-18 | 임베딩 · 재순위 모델 미세조정 검토 (기성 모델로 더 안 오를 때만) | 3단계 | 이채연 | EV-04a | |

### STORIX-AI-Hub

| No | 작업 | 단계 | 담당 | 먼저 필요한 것 | 진행 |
| --- | --- | --- | --- | --- | --- |
| HUB-01 | 비공개 레포, 매니페스트 형식 (팩 이름 · 코드 커밋 · 모델 · 데이터 시점 · 평가 기준). 평가 세트 · 작품 목록 팩 보관은 1단계로 앞당김 | 2단계 | 이수아 | AI-04c | |
| HUB-02 | Actions: S3 데이터 받기 → ES 8.18 (nori) 컨테이너 → 색인 | 2단계 | 이수아 | BE-14 | |
| HUB-03 | 평가 게이트: 새 팩으로 평가 세트 실행, 지금 버전과 비교해 PR 코멘트, 기준 미달이면 중단. 기준값은 이채연과 같이 | 2단계 | 이수아 | EV-03 · AI-01c | |
| HUB-04 | 팩 게시: ES 스냅샷 → 비공개 S3, sha256 기록 | 2단계 | 이수아 | HUB-02 | |
| HUB-05 | 배포: prod 에 스냅샷 복원 → 증분 따라잡기 → 스모크 검색 → 별칭 교체 | 2단계 | 이수아 | HUB-04 | |
| HUB-06 | 롤백: 매니페스트 되돌리면 이전 팩으로 별칭 복귀 | 2단계 | 이수아 | HUB-05 | |
| HUB-07 | 버전별 평가 숫자 기록 (`reports/`). 기록은 이수아, 해석 · 개선 방향은 이채연 | 2단계 | 이수아 · 이채연 | HUB-03 | |
| HUB-08 | ES 메모리 확인 (UGC 색인 전). ES 는 prod 서버에 그대로 둔다 (모니터링 서버로 옮기는 안 [BE#439](https://github.com/Team-STORIX/STORIX-BE-2.0/issues/439) 은 12-26 취소, 모니터링 서버 삭제) | 2단계 | 이수아 | - | |

### 평가 (`eval/` + Hub 리포트)

| No | 작업 | 단계 | 담당 | 먼저 필요한 것 | 진행 |
| --- | --- | --- | --- | --- | --- |
| EV-01a | 질문 작성 50~100개, 질문 유형 태그 (장르 · 외형 · 독자 평가 등). 생성형 AI 로 초안 | 0단계 | 이채연 | - | |
| EV-01b | 질문마다 정답 작품 표시 | 0단계 | 이채연 | EV-01a | |
| EV-01c | 질문 · 정답 검수 (기획 · 작품 잘 아는 사람) | 0단계 | 이채연 | EV-01b | |
| EV-02 | 범위 밖 · 프롬프트 인젝션 · 19금 처리 질문 세트와 결과 분석 | 0단계 | 이수아 | - | 🟡 [#24](https://github.com/Team-STORIX/STORIX-AI/pull/24) 형식 · 채점 기준, 세트 19금 기대 결과를 [#86](https://github.com/Team-STORIX/STORIX-AI/pull/86) 정책에 맞춤 [Hub#12](https://github.com/Team-STORIX/STORIX-AI-Hub/pull/12). 결과 분석은 평가를 돌린 뒤 |
| EV-03 | Recall@10 · Precision@5 · 후보 밖 비율 · 성인 노출 채점 스크립트. CLI, 결과 JSON | 1단계 | 이채연 | EV-01c | ✅ [#71](https://github.com/Team-STORIX/STORIX-AI/pull/71) |
| EV-04a | 검색 쪽: MVP 출시 기준 측정, v2 비교표 | 1단계 · 2단계 | 이채연 | EV-03 | |
| EV-04b | 답변 · 정책 쪽: 실패 원인 분류(검색 누락 · 지어냄 · 정책 위반 · 말투)와 개선 우선순위 | 1단계 · 2단계 | 이수아 | EV-03 · EV-02 | |
| EV-05a | 서버 지표 대시보드: 응답 시간 · 오류율 · 범위 밖 비율 · 토큰 · 비용 | 1단계 | 이수아 | BE-13 | ✅ [BE#464](https://github.com/Team-STORIX/STORIX-BE-2.0/pull/464) |
| EV-05b | GA 이벤트 명세: 진입 · 온보딩 · 카드 노출 · 클릭 · 관심작품 추가, 파라미터(message_id · pipeline_version · rank · works_id). 질문 원문은 보내지 않음 | 1단계 | 이채연 | AI-02 | |
| EV-05c | 재질문 · 대화당 추천 횟수 집계(이수아), 버전별 카드 클릭률 해석(이채연) | 1단계 · 2단계 | 이수아 · 이채연 | EV-05a · EV-05b | |

## 2. 작업 순서

`←` 는 상대 작업을 기다림

### 0단계 (준비)

| 순서 | 이수아 | 이채연 |
| --- | --- | --- |
| 1 | ✅ AI-02 계약 | EV-01a 질문 작성 · 유형 태그 |
| 2 | ✅ AI-01a 뼈대 · 로컬 실행 | EV-01b 정답 표시 |
| 3 | ✅ BE-12 SSE mock | AI-09a 프롬프트 |
| 4 | ✅ AI-01b Docker · CI · 배포 | AI-09b 고정 문구 |
| 5 | 🟡 EV-02 정책 질문 세트 | EV-01c 검수 |
| 6 | | AI-03a 임베딩 비교 |

맞춤 지점: 계약 리뷰(채점 JSON · 도구 스키마 초안, AI-02 ↔ AI-09a 전), 로컬 실행 같이 확인(AI-01a ↔ AI-03a 전), 임베딩 모델 결정(서버 메모리 기준, AI-01b ↔ AI-03a)

### 1단계 (MVP)

| 순서 | 이수아 | 이채연 |
| --- | --- | --- |
| 1 | ✅ BE-01 도메인 · 엔티티 | AI-03b 경량화 |
| 2 | ✅ BE-02 진입 + 온보딩 | AI-04b embed_text 규칙 |
| 3 | ✅ BE-04 지난 대화 | EV-03 채점 스크립트 |
| 4 | ✅ BE-05 챗봇 설정 | AI-08b **같이** (이수아 23) |
| 5 | ✅ BE-06 예시 질문 | AI-11b ← AI-11a |
| 6 | ✅ BE-09 사용자 맥락 내부 API | EV-05b GA 명세 |
| 7 | ✅ AI-08a Sonnet 스트리밍 · 파싱 | EV-04a 출시 기준 측정 |
| 8 | ✅ AI-10 SSE 변환 | |
| 9 | ✅ BE-03 질문 API | |
| 10 | ✅ BE-11 커넥션 분리 · 대화 저장 | |
| 11 | ✅ AI-11a 대화 맥락 저장 · 전달 | |
| 12 | ✅ BE-07 추천 검증 · 카드 정보 | |
| 13 | ✅ BE-08 19금 · 서재 전달 | |
| 14 | ✅ BE-13 지표 | |
| 15 | ✅ EV-05a 대시보드 | |
| 16 | ✅ AI-04a ES 매핑 (벡터 필드는 AI-03a 뒤) | |
| 17 | ✅ AI-06 조건 추출 | |
| 18 | ✅ AI-07a 필터 | |
| 19 | ✅ AI-04c 전체 색인 (벡터는 AI-04b 뒤) | |
| 20 | ✅ AI-07b 검색 (BM25 먼저, 벡터 들어오면 하이브리드) | |
| 21 | ✅ AI-05 증분 색인 API | |
| 22 | ✅ BE-10 적재 때 색인 호출 | |
| 23 | ✅ AI-08b **같이** (이채연 4) · AI-08c 기획 맞춤 | |
| 24 | AI-01c 하네스 ← EV-03 | |
| 25 | EV-04b 오류 원인 분석 ← EV-03 | |

맞춤 지점: 검색은 벡터 없이 먼저 끝까지 연결(조건 추출 → 필터 → BM25 → 답변)하고 벡터는 나중에 붙인다. 임베딩 모델 결정 → 벡터 필드 추가(AI-03a → AI-04a 2차), embed_text 규칙 → 벡터 적재(AI-04b → AI-04c 2차), 조건 추출 항목 · 장르 값 같이 정하기(AI-06), 채점 스크립트 → 하네스 · 오류 분석(EV-03 → 24 · 25), 도구 스키마 설계 · 처음으로 끝까지 연결(23 ↔ 4), 대화 맥락 형식 전달(AI-11a → AI-11b), **출시 판단**(EV-04b · EV-04a)

### 2단계 (v2)

| 순서 | 이수아 | 이채연 |
| --- | --- | --- |
| 1 | EV-05c 재질문 집계 **같이** | AI-12 묶기 · 재순위 + 인기 점수 |
| 2 | AI-14a 표지 라벨 설계 | EV-05c 클릭률 해석 **같이** |
| 3 | HUB-01 레포 · 매니페스트 | AI-14b 표지 라벨링 ← AI-14a |
| 4 | BE-14 S3 내보내기 | HUB-07 평가 해석 **같이** (이수아 11) |
| 5 | HUB-02 색인 빌드 | AI-15 UGC 색인 ← HUB-08 |
| 6 | HUB-03 평가 게이트 | AI-13 근거 검증 · 스포일러 |
| 7 | HUB-04 팩 게시 | AI-16b 요약 프롬프트 ← AI-16a |
| 8 | HUB-05 prod 복원 · 별칭 교체 | |
| 9 | HUB-06 롤백 | |
| 10 | HUB-08 ES 메모리 확인 | |
| 11 | HUB-07 평가 리포트 **같이** (이채연 4) | |
| 12 | AI-16a 대화 요약 저장 · 보관 기간 | |

맞춤 지점: 인기 점수 데이터 형식(BE 제공 ↔ AI-12), 표지 라벨 설계 공동 검토 → 라벨링(AI-14a → AI-14b), Hub 준비 끝(3~9) → 표지 라벨 반영 색인 첫 배포, ES 용량 확인 → UGC 색인(HUB-08 → AI-15), 요약 저장 형식 → 요약 프롬프트(AI-16a → AI-16b), **v2 배포 판단**(HUB-07)

---

작성자 : 이수아

업데이트 날짜 : 2026-11-27
