import asyncio

import pytest

from schemas.search import SearchPolicy, SearchStreamRequest
from serving.search.models import Adult, Conditions
from serving.search.client.fallback import NoConditionExtractor
from serving.search.extract import extract
from serving.search.candidates import find_candidates, include_adult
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


@pytest.mark.parametrize(
    ("setting", "stated", "expected"),
    [(False, None, False), (True, None, True), (False, True, True), (True, False, False)],
)
def test_include_adult_prefers_stated_condition_over_setting(setting, stated, expected):
    request = SearchStreamRequest(chat_id=1, message_id=2, user_id=3, question="로판",
                                  policy=SearchPolicy(adult_default=setting, adult_verified=False))
    adult = {None: Adult.UNSPECIFIED, True: Adult.INCLUDE, False: Adult.EXCLUDE}[stated]
    state = SearchState(request=request, conditions=Conditions(adult=adult))
    assert include_adult(state) is expected
