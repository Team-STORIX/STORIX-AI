import asyncio

import pytest

from schemas.search import SearchPolicy, SearchStreamRequest
from serving.search.models import Adult, Conditions
from serving.search.client.fallback import NoConditionExtractor
from serving.search.extract import extract
from serving.search.candidates import adult_blocked, find_candidates, include_adult, only_adult_asked
from serving.search.client.fallback import NotReadyCandidateFinder
from serving.search.exceptions import SearchUnavailable
from serving.search.models import Candidate, SearchState


def make_state() -> SearchState:
    request = SearchStreamRequest(chat_id=1, message_id=2, user_id=3, question="로판",
                                  policy=SearchPolicy(adult_default=False, adult_verified=False))
    return SearchState(request=request)


class OneFinder:
    async def find(self, state):
        return [Candidate(work_id=7, title="작품", works_type="WEBTOON")]


def test_extract_without_conditions_keeps_defaults():
    state = asyncio.run(extract(make_state(), NoConditionExtractor()))
    assert state.conditions == Conditions()
    assert state.usage == []


def test_search_fills_candidates():
    state = asyncio.run(find_candidates(make_state(), OneFinder()))
    assert [c.work_id for c in state.candidates] == [7]


def test_search_not_ready_raises():
    with pytest.raises(SearchUnavailable):
        asyncio.run(find_candidates(make_state(), NotReadyCandidateFinder()))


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
