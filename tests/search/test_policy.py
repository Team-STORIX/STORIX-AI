"""추천 정책 (serving/search/policy.py): 19금 · 작품 유형 · 빼는 작품."""

import pytest

from schemas.search import ChatContext, SearchPolicy, SearchStreamRequest
from serving.search.models import Adult, Conditions, SearchState
from serving.search.policy import adult_blocked, excluded_ids, include_adult, only_adult_asked, work_types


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
    ("setting", "stated", "expected"),
    [(False, None, False), (True, None, True), (False, True, True), (True, False, False)],
)
def test_verified_user_question_wins_over_setting(setting, stated, expected):
    assert include_adult(adult_state(setting, True, stated)) is expected


@pytest.mark.parametrize(("setting", "stated"), [(False, None), (True, None), (False, True), (True, True), (True, False)])
def test_unverified_user_never_gets_adult(setting, stated):
    state = adult_state(setting, False, stated)
    assert include_adult(state) is False
    assert adult_blocked(state) is (stated is True)


def test_only_adult_asked_when_no_other_clue():
    assert only_adult_asked(adult_state(False, False, True)) is True
    assert only_adult_asked(adult_state(False, False, True, work_types=("WEBTOON",))) is True  # 유형만은 단서 아님
    assert only_adult_asked(adult_state(False, False, True, keywords=("피폐",))) is False
    assert only_adult_asked(adult_state(False, False, True, genres=("BL",))) is False
    assert only_adult_asked(adult_state(False, True, True)) is False  # 인증됐으면 막히지 않음


def test_work_types_question_overrides_setting():
    assert work_types(state(policy_types=("WEBTOON",))) == ["WEBTOON"]
    assert work_types(state(Conditions(work_types=("WEBNOVEL",)), policy_types=("WEBTOON",))) == ["WEBNOVEL"]
    assert work_types(state()) == []


def test_excluded_ids_library_shown_reference_but_keep_target():
    s = state(Conditions(exclude_work_ids=(5,)), library=(1, 2), shown=(3, 4, 5, 9), target=(4,), reference=(9, 3))
    assert excluded_ids(s) == [1, 2, 5, 3, 9]


def test_library_wins_over_target():
    assert 1 in excluded_ids(state(library=(1,), target=(1,)))
