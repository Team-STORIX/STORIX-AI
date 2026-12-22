import asyncio

import pytest

from schemas.search import SearchPolicy, SearchStreamRequest
from serving.search.candidates import find_candidates
from serving.search.client.fallback import NoConditionExtractor, NotReadyCandidateFinder
from serving.search.exceptions import SearchUnavailable
from serving.search.extract import extract
from serving.search.models import Candidate, Conditions, SearchState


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


def test_preferred_work_becomes_reference_when_no_clues():
    seen = {}

    class Spy(OneFinder):
        async def find(self, state):
            seen["reference"], seen["preferred"] = state.reference_work_ids, state.from_preferred
            return await super().find(state)

    request = make_state().request.model_copy(update={"policy": SearchPolicy(
        adult_default=False, adult_verified=False, preferred_work_id=42)})
    asyncio.run(find_candidates(SearchState(request=request), Spy()))
    assert seen == {"reference": (42,), "preferred": True}

    asyncio.run(find_candidates(SearchState(request=request, conditions=Conditions(keywords=("회귀",))), Spy()))
    assert seen == {"reference": (), "preferred": False}
