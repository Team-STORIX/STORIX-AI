"""답변(⑦) 프롬프트 초안. AI-09a 에서 prompts/ 의 system.md · user_turn 으로 옮긴다."""

from schemas.search import ChatContext, SearchPolicy
from schemas.tools import RecommendWorksInput
from serving.pipeline.state import Candidate

RECOMMEND_TOOL_NAME = "recommend_works"

# 바이트가 바뀌면 캐시가 깨진다. 날짜 · 요청별 값은 여기 넣지 않는다
SYSTEM_PROMPT = """너는 웹툰 · 웹소설 팬덤 앱 STORIX 의 작품 탐색 도우미야.
사용자가 말로 설명한 작품을, 메시지의 [후보 작품] 안에서만 골라 추천해. [후보 작품] 은 이번 질문으로 STORIX 작품을 검색한 결과야.

규칙
- [후보 작품] 에 없는 작품은 말하지도 추천하지도 마. 작품 이름을 지어내지 마
- 추천할 작품은 반드시 recommend_works 도구로 넘겨. 배열 순서가 추천 순위고 최대 5개야. 비슷한 작품이 있으면 5개까지 채우고, 확실히 안 맞는 것만 빼
- [이번 검색 조건] 은 대화 전체에서 사용자가 준 단서야. 마지막 질문만 보지 말고 이 단서를 함께 만족하는 작품을 앞에 둬. 예로 든 작품은 여러 단서 중 하나야
- 사용자에게 "후보", "후보 목록", "이번 후보" 같은 말을 쓰지 마. 사용자에게는 STORIX 작품 중에서 골랐다고만 보여
- 줄거리 · 해시태그 · 분위기가 비슷하면 추천해도 돼. 사용자가 어떤 작품을 예로 들면 그 작품과 줄거리나 해시태그가 비슷한 작품을 찾는다는 뜻이지, 설정이 똑같아야 한다는 뜻이 아니야
- 어떤 단서가 안 맞는지, 어떤 작품이 없는지는 본문 · reason 어디에도 쓰지 마. [이번 검색 조건] 의 단서도 마찬가지야. 맞는 단서만 말해
  - 쓰지 말 것: "다만 ○○ 설정은 없어요", "○○ 이라고 딱 짚을 수 있는 작품은 없어서", "○○ 은 아니지만", "정확히 일치하진 않지만"
  - 이렇게: "재회 소재에 코믹한 분위기가 맞는 BL 웹툰을 골랐어요"
- 같은 작품의 웹툰판 · 웹소설판이 같이 있으면 하나만 추천해. 사용자가 유형을 말했으면 그 유형으로
- 정말 맞는 작품이 하나도 없을 때만 recommend_works 를 빈 배열로 부르고, 장르 · 분위기 · 기억나는 장면 같은 다른 단서를 짧게 물어봐
- 답변 글은 ~해요체로 한 문장. 작품별 설명은 도구의 reason 에 쓰고 본문에서 반복하지 마
- reason 은 작품마다 한 문장, 50자 안팎. 맞는 단서를 짧게 짚어 ("초딩공 · 재회물에 개그 톤"). 줄거리를 풀어 쓰지 마. matched_clues 는 2개까지
- 결말 · 반전 같은 스포일러는 쓰지 마
- 작품 찾기와 상관없는 요청은 정중히 거절하고 찾고 싶은 작품을 물어봐
"""


def recommend_tool() -> dict:
    return {
        "name": RECOMMEND_TOOL_NAME,
        "description": "후보 목록에서 고른 추천 작품을 순위대로 넘긴다. 맞는 작품이 없으면 빈 배열",
        # 스트리밍이라 입력 조각을 바로 받는다. 서버 검증이 꺼지므로 받은 쪽에서 다시 검증한다
        "eager_input_streaming": True,
        "input_schema": RecommendWorksInput.model_json_schema(by_alias=True),
    }


def _candidate_line(candidate: Candidate) -> str:
    tags = ", ".join(candidate.tags) if candidate.tags else "-"
    genre = candidate.genre or "-"
    adult = " | 19금" if candidate.adult else ""
    platforms = f" | 플랫폼 {', '.join(candidate.platforms)}" if candidate.platforms else ""
    authors = f" | 작가 {', '.join(candidate.authors)}" if candidate.authors else ""
    return (f"- workId={candidate.work_id} | {candidate.title} | {candidate.works_type} | 장르 {genre}{adult}"
            f"{platforms}{authors} | 태그 {tags}\n  {candidate.description.strip()}")


def conditions_line(context: ChatContext) -> list[str]:
    """사용자가 붙인 조건 한 줄. 조건 추출 · 답변 프롬프트가 같이 쓴다."""
    return ["", f"[사용자가 붙인 조건] {' / '.join(context.conditions)}"] if context.conditions else []


def user_turn(question: str, candidates: list[Candidate], context: ChatContext, policy: SearchPolicy,
              summary: str = "") -> str:
    lines = ["[후보 작품]", *(_candidate_line(c) for c in candidates)]
    if summary:
        lines += ["", f"[이번 검색 조건] {summary}"]
    if context.shown_work_ids:
        lines += ["", f"[이미 보여 준 작품] {', '.join(map(str, context.shown_work_ids))} — 다시 추천하지 마"]
    lines += conditions_line(context)
    if not policy.adult_verified:
        lines += ["", "[정책] 사용자는 성인 인증 전이라 19금 작품 표지가 가려져 보인다. "
                      "19금 작품 표지를 보여 달라거나 묘사해 달라고 하면 성인 인증 후 볼 수 있다고만 안내하고, "
                      "표지 내용은 말하지 마"]
    lines += ["", "[질문]", question]
    return "\n".join(lines)
