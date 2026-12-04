# prompts

답변(⑦) 프롬프트. `serving/search/service/prompt.py` 가 읽어서 조립한다.

| 파일 | 내용 |
| --- | --- |
| `system.md` | 역할 · 규칙 · 말투(~해요체). 고정 |
| `user_turn.jinja` | 질문마다 바뀌는 후보 작품 · 이번 검색 조건 · 이미 보여 준 작품 · 사용자가 붙인 조건 · 19금 정책 · 질문 |

- 고정 부분(`system.md`)을 앞에 둬야 프롬프트 캐싱이 걸린다. 날짜 · 사용자별 값은 넣지 않는다
- 서버가 그대로 내보내는 고정 문구(범위 밖 · 작품 없음 · 결과 없음)는 `serving/search/service/fixed_text.py`
- 좋은 답변 예시(`examples.md`)는 아직 없다. 넣으면 답변이 바뀌니 평가 점수와 같이 올린다
- 글을 바꾸면 평가 세트(`eval/`)로 바꾸기 전과 점수를 비교하고 나아졌을 때만 올린다
- `user_turn.jinja` 는 Jinja2 (`trim_blocks` · `lstrip_blocks`). 블록 태그 줄은 결과에 빈 줄을 남기지 않는다. 모양은 `tests/test_prompt_files.py` 가 지킨다
