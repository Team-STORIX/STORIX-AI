"""prompts/ 파일로 옮긴 답변 프롬프트 (AI-09a). 글 내용이 아니라 조립 결과의 모양을 지킨다."""

from schemas.search import ChatContext, SearchPolicy
from serving.chat.fixed_text import (
    ADULT_REQUIRED_TEXT,
    ADULT_SETTING_OFF_TEXT,
    INAPPROPRIATE_TEXT,
    OFF_TOPIC_TEXT,
    WORK_NOT_FOUND_TEXT,
    no_result_text,
)
from serving.answer.prompt import PROMPTS_DIR, SYSTEM_PROMPT, user_turn
from serving.search.models import Candidate


def policy(verified: bool) -> SearchPolicy:
    return SearchPolicy.model_validate({"adultDefault": False, "adultVerified": verified})


def test_system_prompt_is_read_from_file_with_unix_newlines():
    assert SYSTEM_PROMPT.startswith("너는 웹툰 · 웹소설 팬덤 앱 STORIX 의 작품 탐색 도우미야.")
    assert "\r" not in SYSTEM_PROMPT  # Windows 체크아웃이어도 바이트가 같아야 캐시가 걸린다
    assert SYSTEM_PROMPT.endswith("\n")
    assert (PROMPTS_DIR / "user_turn.jinja").exists()


def test_user_turn_minimal():
    text = user_turn("회귀물", [Candidate(1, "작품 가", "WEBTOON")], ChatContext(), policy(True))
    assert text == "[후보 작품]\n- workId=1 | 작품 가 | WEBTOON | 장르 - | 태그 -\n  \n\n[질문]\n회귀물"


def test_user_turn_full():
    candidate = Candidate(
        7, "작품 <나>", "WEBNOVEL", "ROFAN", "  설명 한 줄 \n", ("회귀", "복수"), True, ("카카오페이지",), ("작가A",)
    )
    context = ChatContext.model_validate({"shownWorkIds": [3, 4], "conditions": ["웹툰만"]})
    text = user_turn("그거 말고 {{다른 거}}", [candidate], context, policy(False), summary="로판 · 회귀")
    assert text == (
        "[후보 작품]\n"
        "- workId=7 | 작품 <나> | WEBNOVEL | 장르 ROFAN | 19금 | 플랫폼 카카오페이지 | 작가 작가A | 태그 회귀, 복수\n"
        "  설명 한 줄\n"
        "\n[이번 검색 조건] 로판 · 회귀\n"
        "\n[이미 보여 준 작품] 3, 4 — 다시 추천하지 마\n"
        "\n[사용자가 붙인 조건] 웹툰만\n"
        "\n[정책] 사용자는 성인 인증 전이라 19금 작품 표지가 가려져 보인다. 19금 작품 표지를 보여 달라거나 "
        "묘사해 달라고 하면 성인 인증 후 볼 수 있다고만 안내하고, 표지 내용은 말하지 마\n"
        "\n[질문]\n그거 말고 {{다른 거}}"
    )


def test_user_turn_keeps_question_as_is():
    # 질문에 템플릿 문법 · HTML 이 있어도 그대로 넘긴다 (이스케이프 · 해석 안 함)
    text = user_turn("  <b>{% if %}\n", [], ChatContext(), policy(True))
    assert text.endswith("[질문]\n  <b>{% if %}\n")


def test_fixed_texts_are_short_haeyo_sentences():
    for text in (OFF_TOPIC_TEXT, WORK_NOT_FOUND_TEXT, ADULT_REQUIRED_TEXT, ADULT_SETTING_OFF_TEXT, INAPPROPRIATE_TEXT,
                 no_result_text(()), no_result_text(("회귀",))):
        assert 0 < len(text) <= 80
        assert text.endswith(("요.", "요?"))


def test_off_topic_is_planning_text():
    assert OFF_TOPIC_TEXT == "저는 스토릭스에서 웹툰과 웹소설을 찾는 일을 도와드려요. 찾고 싶은 작품을 알려 주세요."


def test_no_result_text_follows_number_of_clues():
    # 기획 02 2-4: 조건이 여럿이면 하나 고르기, 하나 이하면 다른 특징 묻기
    assert no_result_text(("학교 배경", "타임리프", "요리")) == (
        "말씀하신 조건에 맞는 작품을 찾지 못했어요. 학교 배경, 타임리프, 요리 중 꼭 포함하고 싶은 조건 하나를 골라 주실래요?")
    assert no_result_text(("회귀",)) == "말씀하신 조건에 맞는 작품을 찾지 못했어요. 다른 특징이 기억나면 알려 주세요."
    assert no_result_text(()) == no_result_text(("회귀",))
