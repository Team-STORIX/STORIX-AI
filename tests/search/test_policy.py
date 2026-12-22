"""추천 정책 (serving/search/policy.py): 19금 · 작품 유형 · 빼는 작품."""

import pytest

from schemas.search import ChatContext, SearchPolicy, SearchStreamRequest
from serving.search.models import Adult, Conditions, Purpose, SearchState
from serving.search.policy import (
    AdultBlock,
    adult_request_blocked,
    excluded_ids,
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
