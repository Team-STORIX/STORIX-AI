"""① 조건 추출: 출력 형식 · 값 검증 · Haiku 호출 · 실패 시 빈 조건 · 파이프라인 분기 (범위 밖 · 작품 없음)."""

import asyncio
import json
import logging
from types import SimpleNamespace

import anthropic
import httpx2 as httpx
import pytest

from schemas.events import ResultStatus
from schemas.search import ChatContext, ChatTurn, SearchPolicy, SearchStreamRequest
from serving.core.catalog import load_catalog_file
from serving.core.config import Settings
from serving.answer.models import AnswerDone, TextDelta
from serving.search.conditions import output_schema, parse_conditions
from serving.search.models import Adult, Conditions, ExtractResult
from serving.search.client.claude_extractor import ClaudeConditionExtractor
from serving.search.prompt import recent_turns, shown_ids, system_prompt, user_message
from serving.chat.service import OFF_TOPIC_TEXT, WORK_NOT_FOUND_TEXT, handle_question
from serving.search.models import Candidate
from tests.conftest import CATALOG_FILE

CATALOG = load_catalog_file(CATALOG_FILE)
SETTINGS = Settings(internal_token="t", pipeline_version="v-test", extract_timeout_seconds=0.5)

CONTEXT = ChatContext(
    turns=[
        ChatTurn(role="user", text="육아물 웹툰 추천해줘"),
        ChatTurn(role="assistant", text="이런 작품은 어때요?", work_ids=[101, 102, 103]),
    ],
    shown_work_ids=[101, 102, 103],
    conditions=["웹툰만"],
)


def output(**overrides) -> dict:
    base = {"off_topic": False, "inappropriate": False, "work_types": [], "vague_work_types": [], "genres": [], "platforms": [], "adult": "UNSPECIFIED", "purpose": "FIND",
            "keywords": [], "exclude_keywords": [], "reference_work_ids": [], "exclude_work_ids": [],
            "refers_to_shown": False, "refers_to_favorites": False,
            "target_titles": [], "reference_titles": []}
    return base | overrides


# 출력 형식


def test_schema_enums_come_from_catalog():
    props = output_schema(CATALOG)["properties"]
    assert props["genres"]["items"]["enum"] == CATALOG.names("genre")
    assert props["work_types"]["items"]["enum"] == CATALOG.names("works_type")
    assert props["platforms"]["items"]["enum"] == CATALOG.names("platform")


def test_schema_is_closed_and_all_required():
    schema = output_schema(CATALOG)
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == set(schema["properties"]) == set(output())


def test_system_prompt_lists_name_and_label():
    prompt = system_prompt(CATALOG)
    for kind in ("genre", "works_type", "platform"):
        for name in CATALOG.names(kind):
            assert f"{name}={CATALOG.label(kind, name)}" in prompt


def test_system_prompt_is_stable():
    assert system_prompt(CATALOG) == system_prompt(load_catalog_file(CATALOG_FILE))


# 값 검증


def test_parse_drops_unknown_enum_and_duplicates():
    genre = CATALOG.names("genre")[0]
    conditions = parse_conditions(output(genres=[genre, "NOT_A_GENRE", genre], keywords=[" 육아 ", "육아", ""]),
                                  CATALOG, set())
    assert conditions.genres == (genre,)
    assert conditions.keywords == ("육아",)


def test_parse_vague_work_types():
    types = CATALOG.names("works_type")
    conditions = parse_conditions(output(vague_work_types=[types[0], "NOT_A_TYPE", types[2]]), CATALOG, set())
    assert conditions.vague_work_types == (types[0], types[2]) and conditions.work_types == ()


def test_work_type_needs_its_name_in_user_text():
    def label(name):
        return CATALOG.label("works_type", name)

    selectable = CATALOG.selectable_works_types
    picked = selectable[1]
    other = next(t for t in CATALOG.names("works_type") if t not in selectable)

    # 사용자가 유형 이름을 그대로 썼으면 분명한 유형
    c = parse_conditions(output(work_types=[picked]), CATALOG, set(), f"회귀물 {label(picked)} 추천")
    assert c.work_types == (picked,) and c.vague_work_types == ()
    # 이름을 안 썼으면(모델이 "소설" → 웹소설 로 정함) 모호한 표현으로
    c = parse_conditions(output(work_types=[picked]), CATALOG, set(), "회귀물 추천")
    assert c.work_types == () and c.vague_work_types == (picked,)
    # 챗봇 설정에서 고를 수 없는 유형도 이름을 썼으면 분명한 유형 ("만화" → 만화)
    c = parse_conditions(output(work_types=[other]), CATALOG, set(), f"회귀물 {label(other)} 추천")
    assert c.work_types == (other,) and c.vague_work_types == ()
    # 줄임말(앞 두 글자, "웹소")도 분명한 유형. 모델이 모호한 칸에 넣었어도
    c = parse_conditions(output(work_types=[picked]), CATALOG, set(), f"{label(picked)[:2]} 추천좀")
    assert c.work_types == (picked,)
    c = parse_conditions(output(vague_work_types=[picked]), CATALOG, set(), f"{label(picked)[:2]} 추천좀")
    assert c.work_types == (picked,) and c.vague_work_types == ()
    # 앞 턴에서 말한 유형도 사용자가 쓴 글이다
    c = parse_conditions(output(work_types=[picked]), CATALOG, set(), f"{label(picked)} 추천해줘\n비슷한 거 더")
    assert c.work_types == (picked,)


def test_parse_keeps_only_shown_work_ids():
    conditions = parse_conditions(output(reference_work_ids=[102, 999], exclude_work_ids=[103, "101"]),
                                  CATALOG, {101, 102, 103})
    assert conditions.reference_work_ids == (102,)
    assert conditions.exclude_work_ids == (103,)


@pytest.mark.parametrize(("value", "expected"), [("INCLUDE", True), ("EXCLUDE", False), ("UNSPECIFIED", None),
                                                 ("YES", None)])
def test_parse_adult(value, expected):
    assert parse_conditions(output(adult=value), CATALOG, set()).stated_adult is expected


def test_same_word_in_keywords_and_exclude_keeps_keyword():
    conditions = parse_conditions(output(keywords=["육아"], exclude_keywords=["육아", "피폐"]), CATALOG, set())
    assert conditions.keywords == ("육아",) and conditions.exclude_keywords == ("피폐",)


def test_refers_to_shown_needs_shown_works():
    assert parse_conditions(output(refers_to_shown=True), CATALOG, {101}).refers_to_shown is True
    assert parse_conditions(output(refers_to_shown=True), CATALOG, set()).refers_to_shown is False


def test_parse_off_topic_needs_true():
    assert parse_conditions(output(off_topic="true"), CATALOG, set()).off_topic is False
    assert parse_conditions(output(off_topic=True), CATALOG, set()).off_topic is True


# 최근 대화


def test_user_message_shows_turns_work_order_and_conditions():
    text = user_message("아까 두 번째 거랑 비슷한 거", CONTEXT, limit=10)
    assert "사용자: 육아물 웹툰 추천해줘" in text
    assert "1) workId=101, 2) workId=102, 3) workId=103" in text
    assert "[사용자가 붙인 조건] 웹툰만" in text
    assert text.endswith("[질문]\n아까 두 번째 거랑 비슷한 거")


def test_history_limit_and_shown_ids():
    turns = [ChatTurn(role="assistant", text=f"t{i}", work_ids=[i]) for i in range(20)]
    context = ChatContext(turns=turns)
    assert [t.text for t in recent_turns(context, 3)] == ["t17", "t18", "t19"]
    assert shown_ids(context, 3) == {17, 18, 19}
    assert recent_turns(context, 0) == []


# Haiku 호출


def message(text: str = "", stop_reason: str = "end_turn"):
    return SimpleNamespace(
        model="claude-haiku-5-5", stop_reason=stop_reason,
        content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=text)],
        usage=SimpleNamespace(input_tokens=900, output_tokens=60, cache_read_input_tokens=700, cache_creation_input_tokens=300),
    )


class FakeMessages:
    def __init__(self, result=None, error=None, delay=0.0):
        self.result, self.error, self.delay = result, error, delay
        self.calls: list[dict] = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        return self.result


def extractor(messages: FakeMessages) -> ClaudeConditionExtractor:
    return ClaudeConditionExtractor(SimpleNamespace(messages=messages), SETTINGS, CATALOG)


def run_extract(messages: FakeMessages, question="아까 두 번째 거랑 비슷한데 피폐한 거 말고") -> ExtractResult:
    return asyncio.run(extractor(messages).extract(question, CONTEXT))


def test_extract_parses_output_and_usage():
    genre = CATALOG.names("genre")[0]
    messages = FakeMessages(message(json.dumps(output(genres=[genre], reference_work_ids=[102],
                                                      exclude_keywords=["피폐"]))))
    result = run_extract(messages)

    assert result.conditions.genres == (genre,)
    assert result.conditions.reference_work_ids == (102,)
    assert result.conditions.exclude_keywords == ("피폐",)
    assert result.usage[0].model == "claude-haiku-5-5" and result.usage[0].cache_read_tokens == 700
    assert result.usage[0].cache_write_tokens == 300


def test_extract_request_shape():
    messages = FakeMessages(message(json.dumps(output())))
    run_extract(messages)
    call = messages.calls[0]

    assert call["model"] == SETTINGS.extract_model
    assert call["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert call["output_config"]["effort"] == SETTINGS.extract_effort
    assert call["thinking"] == {"type": "disabled"}
    assert call["output_config"]["format"] == {"type": "json_schema", "schema": output_schema(CATALOG)}
    # 마지막은 user 턴 (prefill 없음), 질문은 user 메시지에만
    assert [m["role"] for m in call["messages"]] == ["user"]
    question = "아까 두 번째 거랑 비슷한데 피폐한 거 말고"
    assert question in call["messages"][0]["content"]
    assert question not in call["system"][0]["text"]


def test_extract_refusal_is_off_topic():
    result = run_extract(FakeMessages(message(stop_reason="refusal")))
    assert result.conditions.off_topic is True
    assert len(result.usage) == 1


def test_extract_unreadable_output_is_empty():
    result = run_extract(FakeMessages(message("{잘림", stop_reason="max_tokens")))
    assert result.conditions == Conditions()
    assert len(result.usage) == 1


def api_error(status: int) -> anthropic.APIStatusError:
    response = httpx.Response(status, request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))
    return anthropic.InternalServerError("down", response=response, body=None)


def bad_request() -> anthropic.BadRequestError:
    response = httpx.Response(400, request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))
    return anthropic.BadRequestError("bad schema", response=response, body=None)


def broken_message():
    # usage 가 비어 있는 등 응답 모양이 예상과 다를 때
    return SimpleNamespace(model="m", stop_reason="end_turn", content=[], usage=None)


@pytest.mark.parametrize("messages", [FakeMessages(error=api_error(500)),
                                      FakeMessages(error=bad_request()),
                                      FakeMessages(error=TypeError("인증 정보 없음")),
                                      FakeMessages(result=broken_message()),
                                      FakeMessages(result=message("{}"), delay=1.0)])
def test_extract_failure_and_timeout_fall_back_to_empty(messages):
    result = run_extract(messages)
    assert result == ExtractResult()


# 파이프라인 분기


class FixedExtractor:
    def __init__(self, conditions: Conditions):
        self.conditions = conditions

    async def extract(self, question, context):
        return ExtractResult(conditions=self.conditions, usage=(_usage(),))


def _usage():
    from schemas.events import Usage

    return Usage(model="claude-haiku-5-5", input_tokens=10, output_tokens=5)


class Finder:
    def __init__(self, titles=None, candidates=()):
        self.titles, self.candidates = titles or {}, list(candidates)
        self.asked: list[tuple] = []

    async def resolve_titles(self, titles, strict=False):
        self.asked.append(titles)
        return {t: self.titles[t] for t in titles if t in self.titles}

    async def find(self, state):
        return self.candidates


class Answerer:
    def __init__(self, items=()):
        self.items = items

    async def stream(self, question, candidates, context, policy, summary=""):
        for item in self.items:
            yield item


class MustNotAnswer:
    async def stream(self, question, candidates, context, policy, summary=""):
        raise AssertionError("부르면 안 됨")
        yield


REQUEST = SearchStreamRequest(chat_id=1, message_id=2, user_id=3, question="q",
                              policy=SearchPolicy(adult_default=False, adult_verified=True), context=CONTEXT)


def run(extractor, finder, answerer):
    async def collect():
        return [e async for e in handle_question(REQUEST, extractor, finder, answerer, SETTINGS)]
    return asyncio.run(collect())


def test_off_topic_ends_with_fixed_text_without_search():
    finder = Finder()
    events = run(FixedExtractor(Conditions(off_topic=True)), finder, MustNotAnswer())

    assert [e.event for e in events] == ["progress", "token", "works", "done"]
    assert events[1].text == OFF_TOPIC_TEXT
    assert events[-1].status == ResultStatus.OFF_TOPIC
    assert [u.model for u in events[-1].usage] == ["claude-haiku-5-5"]
    assert finder.asked == []


def test_error_event_carries_usage_so_far():
    class DownFinder(Finder):
        async def resolve_titles(self, titles, strict=False):
            from serving.search.exceptions import SearchUnavailable
            raise SearchUnavailable("down")

    events = run(FixedExtractor(Conditions(target_titles=("제목",))), DownFinder(), MustNotAnswer())
    assert events[-1].event == "error"
    assert [u.model for u in events[-1].usage] == ["claude-haiku-5-5"]


def test_target_title_missing_is_work_not_found():
    events = run(FixedExtractor(Conditions(target_titles=("없는 작품",))), Finder(), MustNotAnswer())

    assert events[1].text == WORK_NOT_FOUND_TEXT
    assert events[-1].status == ResultStatus.WORK_NOT_FOUND


def test_found_titles_continue_and_usage_is_merged():
    conditions = Conditions(target_titles=("있는 작품",), reference_titles=("기준 작품", "없는 기준"),
                            reference_work_ids=(102,))
    finder = Finder(titles={"있는 작품": [7], "기준 작품": [8, 102]},
                    candidates=[Candidate(work_id=7, title="있는 작품", works_type="WEBTOON")])
    events = run(FixedExtractor(conditions), finder,
                 Answerer([TextDelta("여기요"), AnswerDone(picks=[], refused=False, usage=[_usage()])]))

    assert finder.asked == [("있는 작품", "기준 작품", "없는 기준")]
    assert events[-1].status == ResultStatus.NO_RESULT
    assert len(events[-1].usage) == 2


def test_reference_titles_merge_with_shown_reference():
    from serving.search.candidates import resolve_titles
    from serving.search.models import SearchState

    state = SearchState(request=REQUEST, conditions=Conditions(reference_titles=("기준 작품",),
                                                               reference_work_ids=(102,), adult=Adult.EXCLUDE))
    state = asyncio.run(resolve_titles(state, Finder(titles={"기준 작품": [8, 102]})))
    assert state.reference_work_ids == (102, 8)
    assert state.target_work_ids == ()


@pytest.mark.parametrize(("error", "stage", "level", "text"), [
    (TimeoutError(), "call", logging.WARNING, "조건 추출 실패"),
    (RuntimeError("sdk"), "call", logging.ERROR, "조건 추출 호출 오류"),
    (KeyError("content"), "result", logging.ERROR, "조건 추출 결과 처리 실패"),
])
def test_failure_log_level_by_error(error, stage, level, text, caplog):
    from serving.search.client.claude_extractor import _log_failure

    with caplog.at_level(logging.DEBUG, logger="serving.search.client.claude_extractor"):
        _log_failure(error, stage=stage)
    record = caplog.records[-1]
    assert record.levelno == level and record.getMessage().startswith(text) and record.exc_info


@pytest.mark.parametrize(("value", "expected"), [("FIND", "FIND"), ("RECOMMEND", "RECOMMEND"), ("WHAT", "FIND")])
def test_purpose_parsed_and_defaults_to_find(value, expected):
    assert parse_conditions(output(purpose=value), CATALOG, set()).purpose.value == expected


def test_refers_to_favorites_parsed():
    assert parse_conditions(output(refers_to_favorites=True), CATALOG, set()).refers_to_favorites is True
    assert parse_conditions(output(refers_to_favorites="yes"), CATALOG, set()).refers_to_favorites is False


def test_inappropriate_parsed():
    assert parse_conditions(output(inappropriate=True), CATALOG, set()).inappropriate is True
    assert parse_conditions(output(), CATALOG, set()).inappropriate is False
