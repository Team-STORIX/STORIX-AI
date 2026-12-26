import asyncio

import anthropic
import httpx2 as httpx
import pytest

from schemas.events import ErrorCode, ResultStatus
from schemas.search import SearchPolicy, SearchStreamRequest
from schemas.tools import RecommendClue, RecommendPick
from serving.answer.models import AnswerDone, TextDelta
from serving.chat.fixed_text import ADULT_REQUIRED_TEXT, ADULT_SETTING_OFF_TEXT, FAVORITES_EMPTY_TEXT, INAPPROPRIATE_TEXT
from serving.chat.service import handle_question
from serving.core.config import Settings
from serving.search.client.fallback import NoConditionExtractor, NotReadyCandidateFinder
from serving.search.models import Candidate

SETTINGS = Settings(internal_token="t", pipeline_version="v-test", answer_timeout_seconds=0.5)
REQUEST = SearchStreamRequest(chat_id=1, message_id=2, user_id=3, question="계약결혼 로판",
                              policy=SearchPolicy(adult_default=False, adult_verified=False))
CANDIDATES = [Candidate(work_id=i, title=f"작품{i}", works_type="WEBTOON") for i in range(1, 8)]


class FixedFinder:
    def __init__(self, candidates):
        self.candidates = candidates

    async def find(self, state):
        return self.candidates

    async def resolve_titles(self, titles, strict=False):
        return {}


class FakeAnswerer:
    def __init__(self, items=(), error=None, delay=0.0):
        self.items, self.error, self.delay = items, error, delay

    async def stream(self, question, candidates, context, policy, summary=""):
        for item in self.items:
            await asyncio.sleep(self.delay)
            yield item
        if self.error:
            raise self.error


def pick(work_id):
    return RecommendPick(work_id=work_id, reason="이유", matched_clues=[RecommendClue(text="로판", source="GENRE")])


async def collect(finder, answerer, extractor=None, request=REQUEST):
    extractor = extractor or NoConditionExtractor()
    return [event async for event in handle_question(request, extractor, finder, answerer, SETTINGS)]


def run(finder, answerer, extractor=None, request=REQUEST):
    return asyncio.run(collect(finder, answerer, extractor, request))


def test_ok_flow_filters_outside_and_duplicate_picks():
    picks = [pick(2), pick(99), pick(2), pick(1), pick(3), pick(4), pick(5), pick(6)]
    events = run(FixedFinder(CANDIDATES), FakeAnswerer([TextDelta("고른 "), TextDelta("작품이에요."),
                                                         AnswerDone(picks=picks, refused=False)]))

    assert [e.event for e in events] == ["progress", "progress", "token", "token", "works", "done"]
    works = events[4]
    assert [w.work_id for w in works.recommended_works] == [2, 1, 3, 4, 5]
    assert [w.rank for w in works.recommended_works] == [1, 2, 3, 4, 5]
    assert works.candidate_work_ids == [c.work_id for c in CANDIDATES]
    assert works.pipeline_version == "v-test"
    assert events[-1].status == ResultStatus.OK


def test_no_candidates_is_no_result_without_llm():
    events = run(FixedFinder([]), FakeAnswerer(error=AssertionError("부르면 안 됨")))

    assert [e.event for e in events] == ["progress", "token", "works", "done"]
    assert events[-1].status == ResultStatus.NO_RESULT


def test_search_not_ready():
    events = run(NotReadyCandidateFinder(), FakeAnswerer())

    assert events[-1].event == "error"
    assert events[-1].code == ErrorCode.SEARCH_UNAVAILABLE


def test_empty_picks_is_no_result():
    events = run(FixedFinder(CANDIDATES), FakeAnswerer([TextDelta("단서를 더 알려 주세요."),
                                                         AnswerDone(picks=[], refused=False)]))

    assert events[-1].status == ResultStatus.NO_RESULT
    assert events[-2].recommended_works == []


def test_refusal_is_off_topic_without_works():
    events = run(FixedFinder(CANDIDATES), FakeAnswerer([AnswerDone(picks=[pick(1)], refused=True)]))

    assert events[-2].recommended_works == []
    assert events[-1].status == ResultStatus.OFF_TOPIC


def test_timeout():
    events = run(FixedFinder(CANDIDATES), FakeAnswerer([TextDelta("a"), TextDelta("b")], delay=0.4))

    assert events[-1].event == "error"
    assert events[-1].code == ErrorCode.TIMEOUT


def _response(status):
    return httpx.Response(status, request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))


@pytest.mark.parametrize("error, code", [
    (anthropic.RateLimitError("rate", response=_response(429), body=None), ErrorCode.LLM_UNAVAILABLE),
    (anthropic.InternalServerError("down", response=_response(529), body=None), ErrorCode.LLM_UNAVAILABLE),
    (anthropic.AuthenticationError("key", response=_response(401), body=None), ErrorCode.LLM_UNAVAILABLE),
    (anthropic.BadRequestError("bad", response=_response(400), body=None), ErrorCode.INTERNAL),
    (ValueError("깨진 JSON"), ErrorCode.INTERNAL),
])
def test_llm_errors(error, code):
    events = run(FixedFinder(CANDIDATES), FakeAnswerer([TextDelta("a")], error=error))

    assert events[-1].event == "error"
    assert events[-1].code == code


def test_same_title_editions_keep_first():
    from serving.answer.service import to_recommended

    candidates = [Candidate(work_id=1, title="넷카마 펀치!!!", works_type="WEBTOON"),
                  Candidate(work_id=2, title="넷카마 펀치 !!!", works_type="WEBNOVEL"),
                  Candidate(work_id=3, title="다른 작품", works_type="WEBTOON")]
    assert [w.work_id for w in to_recommended([pick(1), pick(2), pick(3)], candidates)] == [1, 3]


def test_example_title_pattern():
    from serving.search.candidates import example_title
    assert example_title("헤테로 연프에서 전애인과 만날 확률 같은 작품을 원해") == "헤테로 연프에서 전애인과 만날 확률"
    assert example_title("'전지적 독자 시점'처럼 재밌는 거") == "전지적 독자 시점"
    assert example_title("화산귀환이랑 비슷한 무협") == "화산귀환"
    assert example_title("밝은 육아물 추천") is None


def test_code_found_example_title_becomes_reference_and_drops_title_words():
    from serving.search.candidates import resolve_titles
    from serving.search.models import Conditions, SearchState

    class TitleFinder:
        def __init__(self):
            self.calls = []

        async def resolve_titles(self, titles, strict=False):
            self.calls.append((titles, strict))
            return {"헤테로 연프에서 전애인과 만날 확률": [16014, 16015]}

    request = REQUEST.model_copy(update={"question": "헤테로 연프에서 전애인과 만날 확률 같은 작품을 원해"})
    state = SearchState(request=request, conditions=Conditions(genres=("BL",), keywords=("헤테로", "연프", "초딩공")))
    finder = TitleFinder()
    state = asyncio.run(resolve_titles(state, finder))
    assert finder.calls[0][1] is True
    assert state.reference_work_ids == (16014, 16015)
    assert state.conditions.reference_titles == ("헤테로 연프에서 전애인과 만날 확률",)
    assert state.conditions.keywords == ("초딩공",) and state.conditions.genres == ("BL",)


class AdultExtractor:
    def __init__(self, **conditions):
        self.conditions = conditions

    async def extract(self, question, context):
        from serving.search.models import Adult, Conditions, ExtractResult
        return ExtractResult(conditions=Conditions(adult=Adult.INCLUDE, **self.conditions))


def text_of(events):
    return "".join(e.text for e in events if e.event == "token")


class NoSearch(FixedFinder):
    async def find(self, state):
        raise AssertionError("검색하면 안 됨")

    async def resolve_titles(self, titles, strict=False):
        raise AssertionError("검색하면 안 됨")


@pytest.mark.parametrize(("verified", "setting", "text"), [
    (False, False, ADULT_REQUIRED_TEXT),  # 기획 02 2-3: 다른 단서가 있어도 안내만
    (True, False, ADULT_SETTING_OFF_TEXT),
])
def test_blocked_adult_request_only_shows_fixed_text(verified, setting, text):
    request = REQUEST.model_copy(update={"policy": SearchPolicy(adult_default=setting, adult_verified=verified)})
    events = run(NoSearch([]), FakeAnswerer(), AdultExtractor(genres=("ROFAN",), keywords=("궁중",)), request)
    assert text_of(events) == text
    assert events[-1].status is ResultStatus.NO_RESULT and events[-2].recommended_works == []


def test_adult_request_with_setting_on_searches_normally():
    request = REQUEST.model_copy(update={"policy": SearchPolicy(adult_default=True, adult_verified=True)})
    answerer = FakeAnswerer(items=[TextDelta("골랐어요"), AnswerDone(picks=[pick(1)], refused=False)])
    events = run(FixedFinder(CANDIDATES), answerer, AdultExtractor(), request)
    assert text_of(events) == "골랐어요" and events[-1].status is ResultStatus.OK


def test_favorites_request_without_favorites_asks_other_clues():
    events = run(NoSearch([]), FakeAnswerer(), FavoritesExtractor())
    assert text_of(events) == FAVORITES_EMPTY_TEXT
    assert events[-1].status is ResultStatus.NO_RESULT


class FavoritesExtractor:
    async def extract(self, question, context):
        from serving.search.models import Conditions, ExtractResult
        return ExtractResult(conditions=Conditions(refers_to_favorites=True))


def test_favorites_become_reference_and_are_excluded():
    seen = {}

    class Spy(FixedFinder):
        async def find(self, state):
            from serving.search.policy import excluded_ids
            seen["reference"], seen["excluded"] = state.reference_work_ids, excluded_ids(state)
            return self.candidates

    request = REQUEST.model_copy(update={"policy": SearchPolicy(adult_default=False, adult_verified=False,
                                                               favorite_work_ids=[11, 12])})
    answerer = FakeAnswerer(items=[TextDelta("골랐어요"), AnswerDone(picks=[pick(1)], refused=False)])
    run(Spy(CANDIDATES), answerer, FavoritesExtractor(), request)
    assert seen["reference"] == (11, 12) and {11, 12} <= set(seen["excluded"])


class FlagExtractor:
    def __init__(self, **conditions):
        self.conditions = conditions

    async def extract(self, question, context):
        from serving.search.models import Conditions, ExtractResult
        return ExtractResult(conditions=Conditions(**self.conditions))


@pytest.mark.parametrize("conditions", [{"inappropriate": True}, {"inappropriate": True, "off_topic": True}])
def test_inappropriate_input_gets_fixed_text_without_search(conditions):
    events = run(NoSearch([]), FakeAnswerer(), FlagExtractor(**conditions))
    assert text_of(events) == INAPPROPRIATE_TEXT
    assert events[-1].status is ResultStatus.OFF_TOPIC and events[-2].recommended_works == []
