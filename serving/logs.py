"""로그 설정. 한 줄 = JSON 하나를 stdout 으로. 각 서버의 Grafana Alloy 가 컨테이너(storix-ai) stdout 을 읽어 Loki 로 보낸다.

필드 이름은 BE logback(LogstashEncoder) 과 같다: @timestamp · message · logger_name · level · stack_trace · app.
level 값은 BE 와 같은 대문자(INFO · WARN · ERROR). Alloy 가 이 키로 Loki level 라벨을 만들어 BE 와 같은 쿼리 · 알림이 된다.

- 요청마다 `bind(messageId=…, chatId=…, traceId=…)` 로 묶으면 그 요청 안의 모든 로그에 붙는다 (contextvars)
- 로그에 따로 붙일 값은 `log.info("…", extra={"fields": {...}})`
- 질문 원문 · 대화 글은 남기지 않는다 (사용자가 쓴 글). 길이 · enum 값 · 건수만
"""

import json
import logging
import sys
from contextvars import ContextVar
from datetime import datetime
from zoneinfo import ZoneInfo

_context: ContextVar[dict] = ContextVar("log_context", default={})

APP = "storix-ai"
SEOUL = ZoneInfo("Asia/Seoul")  # BE logback timeZone 과 같게
# Python 레벨 이름 → BE(logback) 레벨 이름
LEVELS = {"WARNING": "WARN", "CRITICAL": "ERROR", "FATAL": "ERROR"}

# 우리 로그를 덮는 라이브러리 로그는 경고부터만
QUIET_LOGGERS = ("httpx", "httpx2", "httpcore", "anthropic", "elastic_transport")
UVICORN_LOGGERS = ("uvicorn", "uvicorn.error", "uvicorn.access")


def bind(**fields) -> None:
    """지금 요청(작업) 안의 로그에 붙일 값. 새 요청은 새 context 라 앞 요청 값이 섞이지 않는다."""
    _context.set({**_context.get(), **{k: v for k, v in fields.items() if v is not None}})


def bound() -> dict:
    return dict(_context.get())


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        data = {
            "@timestamp": datetime.fromtimestamp(record.created, SEOUL).isoformat(timespec="milliseconds"),
            "level": LEVELS.get(record.levelname, record.levelname),
            "logger_name": record.name,
            "message": record.getMessage(),
            "app": APP,
            **_context.get(),
        }
        fields = getattr(record, "fields", None)
        if isinstance(fields, dict):
            data.update(fields)
        if record.exc_info:
            data["stack_trace"] = self.formatException(record.exc_info)
        return json.dumps(data, ensure_ascii=False, default=str)


def setup_logging(level: str = "INFO", json_format: bool = True) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter() if json_format
                         else logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level.upper())
    # uvicorn 은 자기 핸들러를 따로 달아서, 떼고 루트로 보내 같은 형식으로 찍는다
    for name in UVICORN_LOGGERS:
        logger = logging.getLogger(name)
        logger.handlers = []
        logger.propagate = True
    for name in QUIET_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
