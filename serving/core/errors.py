"""스트림 시작 전 오류를 한 모양으로. 응답 본문은 `error` 이벤트와 같은 `{code, message}`.

| 언제 | 상태 | code |
| --- | --- | --- |
| 토큰 틀림 · 없는 경로 같은 HTTP 오류 | 그 상태 그대로 (401 · 404 · 405 …) | `INVALID_REQUEST` (5xx 면 `INTERNAL`) |
| 요청 본문 형식 틀림 | 422 | `INVALID_REQUEST` + 틀린 칸 이름(`fields`) |
| 그 밖의 예외 | 500 | `INTERNAL` |

- 스트림이 시작된 뒤 오류는 여기로 오지 않는다. 상태 200 이 이미 나가서 chat/service · chat/sse 가 `error` 이벤트로 보낸다
- 422 는 칸 이름만 돌려준다. FastAPI 기본 응답은 틀린 칸의 입력 값(질문 · 대화 글)을 그대로 담아서 쓰지 않는다
- Spring 은 2xx 가 아니면 본문을 읽지 않고 상태만 로그에 남긴 뒤 앱에 INTERNAL 로 넘긴다. 본문은 로그 · 디버깅용
"""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Receive, Scope, Send

from schemas.events import ErrorCode
from serving.core.logs import bind

log = logging.getLogger(__name__)

TRACE_ID_HEADER = b"x-trace-id"
MAX_TRACE_ID_LENGTH = 128  # Spring 이 넘기는 X-Trace-Id 최대 길이와 같다

HTTP_MESSAGES = {
    401: "인증 토큰이 맞지 않아요",
    403: "권한이 없어요",
    404: "없는 경로예요",
    405: "허용하지 않는 메서드예요",
}


def error_body(code: ErrorCode, message: str, **extra) -> dict:
    return {"code": code.value, "message": message, **extra}


async def http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    code = ErrorCode.INTERNAL if exc.status_code >= 500 else ErrorCode.INVALID_REQUEST
    message = HTTP_MESSAGES.get(exc.status_code, "잘못된 요청이에요" if exc.status_code < 500 else "서버 오류예요")
    return JSONResponse(error_body(code, message), status_code=exc.status_code, headers=getattr(exc, "headers", None))


async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    # 입력 값(input) · 메시지(msg) 는 사용자 글을 담을 수 있어 칸 위치(loc) 만 남긴다
    fields = sorted({".".join(str(part) for part in error.get("loc", ())) for error in exc.errors()})
    log.warning("요청 형식 오류", extra={"fields": {"invalidFields": fields}})
    return JSONResponse(error_body(ErrorCode.INVALID_REQUEST, "요청 형식이 맞지 않아요", fields=fields),
                        status_code=422)


async def unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    log.exception("처리하지 못한 예외", extra={"fields": {"path": request.url.path}})
    return JSONResponse(error_body(ErrorCode.INTERNAL, "서버 오류예요"), status_code=500)


class TraceIdMiddleware:
    """요청이 들어오자마자 X-Trace-Id 를 로그 문맥에 붙인다. 라우트에 닿기 전에 실패해도 오류 로그에 traceId 가 남는다."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            raw = dict(scope.get("headers") or []).get(TRACE_ID_HEADER)
            trace_id = raw.decode("latin-1") if raw else None
            if trace_id and len(trace_id) <= MAX_TRACE_ID_LENGTH:
                bind(traceId=trace_id)
        await self.app(scope, receive, send)


def install(app: FastAPI) -> None:
    app.add_exception_handler(StarletteHTTPException, http_error)
    app.add_exception_handler(RequestValidationError, validation_error)
    app.add_exception_handler(Exception, unexpected_error)
    app.add_middleware(TraceIdMiddleware)
