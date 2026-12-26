"""추천 정책 (serving/search/policy.py): 19금 · 작품 유형 · 빼는 작품."""

import pytest

from schemas.search import ChatContext, SearchPolicy, SearchStreamRequest
from serving.search.models import Adult, Conditions, Purpose, SearchState
from serving.search.policy import (
    AdultBlock,
    adult_request_blocked,
    excluded_ids,
    favorite_reference,
    favorites_missing,
    include_adult,
    preferred_reference,
    work_types,
)


def state(conditions=Conditions(), policy_types=(), library=(), shown=(), target=(), reference=()) -> SearchState:
    request = SearchStreamRequest(
        chat_id=1, message_id=2, user_id=3, question="q",
        policy=SearchPolicy(adult_default=False, adult_verified=True, work_types=list(policy_types),
                            excluded_work_ids=list(library)),
        context=ChatContext(shown_work_ids=list(shown)),
    )
    return SearchState(request=request, conditions=conditions, target_work_ids=tuple(target),
                       reference_work_ids=tuple(reference))


def adult_state(setting: bool, verified: bool, stated: bool | None, **conditions) -> SearchState:
    request = SearchStreamRequest(chat_id=1, message_id=2, user_id=3, question="로판",
                                  policy=SearchPolicy(adult_default=setting, adult_verified=verified))
    adult = {None: Adult.UNSPECIFIED, True: Adult.INCLUDE, False: Adult.EXCLUDE}[stated]
    return SearchState(request=request, conditions=Conditions(adult=adult, **conditions))


@pytest.mark.parametrize(
    ("verified", "setting", "stated", "expected"),
    [
        (True, True, None, True), (True, True, True, True), (True, True, False, False),  # 켬: "19금 빼고" 만 뺀다
        (True, False, None, False), (True, False, True, False),  # 꺼짐: 질문이 설정을 넘지 않는다
        (False, True, None, False), (False, True, True, False), (False, False, True, False),  # 인증 전: 항상 뺀다
    ],
)
def test_adult_only_when_verified_and_setting_on(verified, setting, stated, expected):
    assert include_adult(adult_state(setting, verified, stated)) is expected


@pytest.mark.parametrize(
    ("verified", "setting", "stated", "expected"),
    [
        (False, False, True, AdultBlock.NOT_VERIFIED), (False, True, True, AdultBlock.NOT_VERIFIED),
        (True, False, True, AdultBlock.SETTING_OFF), (True, True, True, None),
        (False, False, None, None), (True, False, False, None),  # 19금을 직접 달라고 하지 않으면 안내 없음
    ],
)
def test_adult_request_blocked_reason(verified, setting, stated, expected):
    assert adult_request_blocked(adult_state(setting, verified, stated, keywords=("로판",))) is expected


def test_work_types_question_overrides_setting():
    assert work_types(state(policy_types=("WEBTOON",))) == ["WEBTOON"]
    assert work_types(state(Conditions(work_types=("WEBNOVEL",)), policy_types=("WEBTOON",))) == ["WEBNOVEL"]
    assert work_types(state()) == []


def test_vague_work_types_follow_setting():
    manhwa = Conditions(vague_work_types=("WEBTOON", "COMIC"))
    novel = Conditions(vague_work_types=("WEBNOVEL", "BOOK"))
    book = Conditions(vague_work_types=("WEBTOON", "WEBNOVEL", "COMIC", "BOOK"))
    # 설정과 겹치는 것만
    assert work_types(state(manhwa, policy_types=("WEBTOON", "WEBNOVEL"))) == ["WEBTOON"]
    assert work_types(state(novel, policy_types=("WEBTOON", "WEBNOVEL"))) == ["WEBNOVEL"]
    assert work_types(state(novel, policy_types=("WEBTOON", "BOOK"))) == ["BOOK"]
    # 다 해당하면 설정 그대로, 겹치는 게 없어도 설정 그대로
    assert work_types(state(book, policy_types=("WEBTOON", "WEBNOVEL"))) == ["WEBTOON", "WEBNOVEL"]
    assert work_types(state(manhwa, policy_types=("WEBNOVEL",))) == ["WEBNOVEL"]
    # 설정이 없으면(상관없음) 그 말이 가리키는 유형 전부
    assert work_types(state(manhwa)) == ["WEBTOON", "COMIC"]
    # 분명히 말한 유형이 먼저
    assert work_types(state(Conditions(work_types=("WEBNOVEL",), vague_work_types=("WEBTOON",)),
                            policy_types=("WEBTOON",))) == ["WEBNOVEL"]


def test_excluded_ids_library_shown_reference_but_keep_target():
    s = state(Conditions(exclude_work_ids=(5,), purpose=Purpose.RECOMMEND), library=(1, 2), shown=(3, 4, 5, 9),
              target=(4,), reference=(9, 3))
    assert excluded_ids(s) == [1, 2, 5, 3, 9]


def test_library_wins_over_target_when_recommending():
    assert 1 in excluded_ids(state(Conditions(purpose=Purpose.RECOMMEND), library=(1,), target=(1,)))


def test_library_kept_when_finding_a_work():
    # 작품 찾기는 이미 본 작품을 찾는 경우가 많아 서재 작품도 결과에 둔다 (기본값 = 애매할 때도 찾기)
    assert excluded_ids(state(Conditions(purpose=Purpose.FIND), library=(1, 2))) == []
    assert excluded_ids(state(library=(1, 2))) == []


def preferred_state(conditions=Conditions(), preferred=42) -> SearchState:
    request = SearchStreamRequest(chat_id=1, message_id=2, user_id=3, question="추천해 줘",
                                  policy=SearchPolicy(adult_default=False, adult_verified=True, preferred_work_id=preferred))
    return SearchState(request=request, conditions=conditions)


def test_preferred_work_used_only_without_clues():
    assert preferred_reference(preferred_state()) == 42
    assert preferred_reference(preferred_state(Conditions(work_types=("WEBTOON",)))) == 42  # 유형만은 단서 아님
    assert preferred_reference(preferred_state(Conditions(keywords=("회귀",)))) is None
    assert preferred_reference(preferred_state(Conditions(genres=("ROFAN",)))) is None
    assert preferred_reference(preferred_state(Conditions(reference_titles=("작품",)))) is None
    assert preferred_reference(preferred_state(preferred=None)) is None


def favorites_state(conditions=Conditions(refers_to_favorites=True), favorites=(9, 8, 7, 6, 5, 4)) -> SearchState:
    request = SearchStreamRequest(chat_id=1, message_id=2, user_id=3, question="내 관심 작품이랑 비슷한 거",
                                  policy=SearchPolicy(adult_default=False, adult_verified=True,
                                                      favorite_work_ids=list(favorites), preferred_work_id=42))
    return SearchState(request=request, conditions=conditions)


def test_favorite_reference_uses_recent_five():
    assert favorite_reference(favorites_state()) == (9, 8, 7, 6, 5)
    assert favorite_reference(favorites_state(Conditions())) == ()  # 관심 작품을 말하지 않으면 안 씀
    assert favorites_missing(favorites_state(favorites=())) is True
    assert favorites_missing(favorites_state()) is False


def test_favorites_request_is_a_clue_so_preferred_is_not_used():
    assert preferred_reference(favorites_state()) is None
