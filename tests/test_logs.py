"""로그: JSON 한 줄 형식, 요청 값 묶기, 질문 하나의 요약 로그 (질문 원문은 안 남김)."""

import asyncio
import contextvars
import json
import logging

from schemas.search import SearchPolicy, SearchStreamRequest
from serving.core.config import Settings
from serving.core.logs import JsonFormatter, bind, bound, setup_logging
from serving.search.service.answer import AnswerDone, TextDelta
from serving.search.service.extract import NoConditionExtractor
from serving.search.service.usecase import handle_question
from serving.search.service.state import Candidate

QUESTION = "비밀스러운 은발 꼬마 육아물"


class Capture(logging.Handler):
    def __init__(self):
        super().__init__()
        self.setFormatter(JsonFormatter())
        self.lines: list[dict] = []

    def emit(self, record):
        self.lines.append(json.loads(self.format(record)))


def capture(logger_name: str) -> Capture:
    handler = Capture()
    logger = logging.getLogger(logger_name)
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    return handler


def test_json_line_has_context_fields_and_error():
    handler = capture("test.logs")

    def emit():
        bind(messageId=2, chatId=1, skip=None)
        try:
            raise RuntimeError("터짐")
        except RuntimeError:
            logging.getLogger("test.logs").exception("실패", extra={"fields": {"stage": "extract"}})

    contextvars.copy_context().run(emit)
    line = handler.lines[-1]
    assert line["message"] == "실패" and line["level"] == "ERROR" and line["logger_name"] == "test.logs"
    assert line["app"] == "storix-ai" and line["@timestamp"].endswith("+09:00")
    assert line["messageId"] == 2 and line["chatId"] == 1 and "skip" not in line
    assert line["stage"] == "extract"
    assert "RuntimeError: 터짐" in line["stack_trace"]


def test_warning_level_uses_be_name():
    handler = capture("test.logs")
    logging.getLogger("test.logs").warning("경고")
    assert handler.lines[-1]["level"] == "WARN"


def test_bind_does_not_leak_between_contexts():
    contextvars.copy_context().run(bind, messageId=1)
    assert "messageId" not in bound()


def test_setup_logging_routes_uvicorn_to_root():
    setup_logging("INFO", json_format=True)
    assert logging.getLogger("uvicorn.access").handlers == []
    assert logging.getLogger("uvicorn.access").propagate is True
    assert isinstance(logging.getLogger().handlers[0].formatter, JsonFormatter)
    assert logging.getLogger("anthropic").level == logging.WARNING
    assert logging.getLogger("httpx2").level == logging.WARNING


class Finder:
    async def find(self, state):
        return [Candidate(work_id=1, title="작품", works_type="WEBTOON")]

    async def resolve_titles(self, titles, strict=False):
        return {}


class Answerer:
    def __init__(self, delay=0.0):
        self.delay = delay

    async def stream(self, question, candidates, context, policy, summary=""):
        await asyncio.sleep(self.delay)
        yield TextDelta("이 작품이에요")
        yield AnswerDone(picks=[], refused=False)


REQUEST = SearchStreamRequest(chat_id=1, message_id=2, user_id=3, question=QUESTION,
                              policy=SearchPolicy(adult_default=False, adult_verified=False))


def summary(handler: Capture) -> dict:
    return next(line for line in handler.lines if line["message"] == "search finished")


def test_summary_log_has_stages_and_no_question_text():
    handler = capture("serving.search.service.usecase")
    settings = Settings(internal_token="t")

    async def go():
        return [e async for e in handle_question(REQUEST, NoConditionExtractor(), Finder(), Answerer(), settings)]

    asyncio.run(go())
    line = summary(handler)
    assert line["status"] == "NO_RESULT" and line["candidates"] == 1 and line["recommended"] == 0
    assert {"extract", "resolveTitles", "search", "answerFirstToken", "answer"} <= set(line["stageMs"])
    assert line["questionLength"] == len(QUESTION)
    assert QUESTION not in json.dumps(line, ensure_ascii=False)


def test_summary_log_when_client_disconnects():
    handler = capture("serving.search.service.usecase")
    settings = Settings(internal_token="t")

    async def go():
        stream = handle_question(REQUEST, NoConditionExtractor(), Finder(), Answerer(), settings)
        await anext(stream)  # progress 하나 받고 끊음
        await stream.aclose()

    asyncio.run(go())
    assert summary(handler)["status"] == "CANCELLED"
