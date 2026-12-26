"""① 조건 추출의 Claude 구현. Haiku 가 질문 · 최근 대화를 읽고 Conditions 칸을 채운다 (structured outputs 로 JSON 만 받음).

실패해도 질문을 막지 않는다. 모델 호출이 실패 · 시간 초과면 빈 조건으로 넘기고, 검색은 질문 원문으로 돈다.
"""

import asyncio
import json
import logging

import anthropic

from schemas.events import Usage
from schemas.search import ChatContext
from serving.core.config import Settings
from serving.search.conditions import output_schema, parse_conditions
from serving.search.models import Conditions, ExtractResult
from serving.search.ports import Catalog
from serving.search.prompt import shown_ids, system_prompt, user_message, user_text

log = logging.getLogger(__name__)


# 실패하면 어떤 경우든 빈 조건으로 진행한다 (질문을 막지 않음). 경우마다 다른 건 로그 수준 · 문구뿐. 위에서부터 맞는 첫 줄
CALL_FAILURES: tuple[tuple[tuple[type[BaseException], ...], int, str], ...] = (
    ((anthropic.AuthenticationError, anthropic.PermissionDeniedError), logging.ERROR,
     "조건 추출 API 키 · 권한 오류 (ANTHROPIC_API_KEY 확인), 빈 조건으로 진행"),
    # 모델 · effort · 스키마 같은 설정 문제라 계속 실패한다. 경고가 아니라 오류로 남긴다
    ((anthropic.BadRequestError,), logging.ERROR, "조건 추출 요청 거절(400), 빈 조건으로 진행. 설정 확인 필요"),
    ((TimeoutError, anthropic.APIError), logging.WARNING, "조건 추출 실패, 빈 조건으로 진행"),
    # 인증 정보 없음 같은 SDK 오류도 질문을 막지 않는다
    ((Exception,), logging.ERROR, "조건 추출 호출 오류, 빈 조건으로 진행"),
)
# 응답 모양이 예상과 달라도 SSE 를 끊지 않는다
RESULT_FAILURE = (logging.ERROR, "조건 추출 결과 처리 실패, 빈 조건으로 진행")


def _log_failure(exc: Exception, stage: str) -> None:
    if stage == "result":
        level, message = RESULT_FAILURE
    else:
        level, message = next((lv, msg) for types, lv, msg in CALL_FAILURES if isinstance(exc, types))
    log.log(level, message, exc_info=exc)


class ClaudeConditionExtractor:
    def __init__(self, client: anthropic.AsyncAnthropic, settings: Settings, catalog: Catalog):
        self._client = client
        self._settings = settings
        self._catalog = catalog
        self._system = system_prompt(catalog)
        self._schema = output_schema(catalog)

    async def extract(self, question: str, context: ChatContext) -> ExtractResult:
        limit = self._settings.extract_history_turns
        try:
            async with asyncio.timeout(self._settings.extract_timeout_seconds):
                message = await self._client.messages.create(
                    model=self._settings.extract_model,
                    max_tokens=self._settings.extract_max_tokens,
                    system=[{"type": "text", "text": self._system, "cache_control": {"type": "ephemeral"}}],
                    thinking={"type": self._settings.extract_thinking},
                    output_config={"effort": self._settings.extract_effort,
                                   "format": {"type": "json_schema", "schema": self._schema}},
                    messages=[{"role": "user", "content": user_message(question, context, limit)}],
                )
        except Exception as exc:
            _log_failure(exc, stage="call")
            return ExtractResult()
        try:
            return self._result(message, question, context, limit)
        except Exception as exc:
            _log_failure(exc, stage="result")
            return ExtractResult()

    def _result(self, message, question: str, context: ChatContext, limit: int) -> ExtractResult:
        usage = (Usage(model=message.model, input_tokens=message.usage.input_tokens,
                       output_tokens=message.usage.output_tokens,
                       cache_read_tokens=message.usage.cache_read_input_tokens or 0,
                       cache_write_tokens=message.usage.cache_creation_input_tokens or 0),)
        if message.stop_reason == "refusal":
            # 안전 분류기가 거절한 질문은 검색 · 답변으로 넘기지 않는다
            return ExtractResult(conditions=Conditions(off_topic=True), usage=usage)
        text = next((block.text for block in message.content if block.type == "text"), "")
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            log.warning("조건 추출 결과를 읽지 못함 stop_reason=%s, 빈 조건으로 진행", message.stop_reason)
            return ExtractResult(usage=usage)
        if not isinstance(data, dict):
            return ExtractResult(usage=usage)
        return ExtractResult(conditions=parse_conditions(data, self._catalog, shown_ids(context, limit),
                                                                  user_text(question, context, limit)), usage=usage)
