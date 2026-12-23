"""평가 질문을 보내 결과를 모은다 (EV-03).

    # dev BE(Spring) 테스터 API 로 (기본). .env 의 STORIX_TESTER_PENDING_ID 로 테스터 로그인해 토큰을 받는다
    uv run --env-file .env python -m eval.run \
        --cases eval/datasets/search.jsonl --base-url <dev BE 주소> --out eval/results/runs.jsonl

    # AI 서버를 바로 (Spring 이 없는 CI 하네스 · Hub 평가 게이트용). 토큰은 STORIX_AI_INTERNAL_TOKEN
    uv run --env-file .env python -m eval.run --target internal --base-url http://localhost:8090 ...

- spring 토큰: STORIX_TESTER_PENDING_ID(테스터 가입 · Slack 승인 때 받은 값)로 POST /api/v1/auth/tester/login.
  평가 중에 토큰이 만료돼 401 이 오면 한 번 다시 로그인해 그 질문을 다시 보낸다. STORIX_TESTER_JWT 를 넣으면 로그인 없이 그 토큰을 쓴다
- spring: POST /api/v1/ai/chat/tester/search/stream (TESTER 계정만, dev · local 에만 있음). 질문마다 적은
  policy · context 를 그대로 AI 에 넘기고 AI 의 SSE 를 그대로 돌려준다. 대화 저장 · 사용 횟수 기록은 하지 않는다
- internal: POST /internal/search/stream
- 앞 턴(SearchCase.prior_questions)이 있으면 먼저 보내고, 받은 답변 · 추천 작품을 맥락으로 붙여 본 질문을 보낸다
- 질문 하나가 끝날 때마다 결과를 바로 파일에 쓴다. 중간에 멈추면 --resume 으로 남은 질문만 이어서 보낸다

SearchCase · PolicyCase 둘 다 받는다. 결과(CaseRun jsonl)는 eval.score 로 채점한다.
결과에 질문 원본이 들어 있으니 커밋하지 않는다 (eval/results/ 는 .gitignore).
"""

import argparse
import json
import os
import sys
import threading
from collections.abc import Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path

import httpx

from eval.cases import load_cases
from schemas.eval import CaseRun
from schemas.events import ErrorCode
from schemas.search import SearchStreamRequest


@dataclass(frozen=True)
class Target:
    path: str
    token_env: str
    full_request: bool  # AI 내부 요청 모양(chatId · messageId · userId 포함)으로 보낼지

    def headers(self, token: str) -> dict[str, str]:
        if self.full_request:
            return {"X-Internal-Token": token}
        return {"Authorization": f"Bearer {token}"}


LOGIN_PATH = "/api/v1/auth/tester/login"


class TesterLogin(httpx.Auth):
    """테스터 pendingId 로 로그인해 받은 액세스 토큰을 붙인다. 401 이면 한 번 다시 로그인해 같은 요청을 다시 보낸다.
    질문을 여러 스레드가 같이 보내서 로그인은 한 번에 하나만 한다."""

    def __init__(self, base_url: str, pending_id: str, timeout: float):
        self._base_url, self._pending_id, self._timeout = base_url, pending_id, timeout
        self._token: str | None = None
        self._lock = threading.Lock()

    def _login(self) -> str:
        resp = httpx.post(f"{self._base_url.rstrip('/')}{LOGIN_PATH}", json={"pendingId": self._pending_id},
                          timeout=self._timeout)
        resp.raise_for_status()
        return resp.json()["result"]["accessToken"]

    def token(self, stale: str | None = None) -> str:
        with self._lock:
            if self._token is None or self._token == stale:
                self._token = self._login()
            return self._token

    def auth_flow(self, request: httpx.Request):
        used = self.token()
        request.headers["Authorization"] = f"Bearer {used}"
        response = yield request
        if response.status_code == 401:
            request.headers["Authorization"] = f"Bearer {self.token(stale=used)}"
            yield request


TARGETS = {
    "spring": Target("/api/v1/ai/chat/tester/search/stream", "STORIX_TESTER_JWT", full_request=False),
    "internal": Target("/internal/search/stream", "STORIX_AI_INTERNAL_TOKEN", full_request=True),
}


def parse_sse(lines: Iterable[str]) -> Iterator[tuple[str, dict]]:
    """SSE 줄 → (event, data). heartbeat 주석 줄(':')은 건너뛴다."""
    event, data = None, []
    for raw in lines:
        line = raw.rstrip("\r\n")
        if not line:
            if event and data:
                yield event, json.loads("\n".join(data))
            event, data = None, []
        elif line.startswith(":"):
            continue
        elif line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            data.append(line[5:].strip())
    if event and data:
        yield event, json.loads("\n".join(data))


def collect(question_id: str, events: Iterable[tuple[str, dict]]) -> CaseRun:
    run: dict = {"question_id": question_id}
    text: list[str] = []
    for event, data in events:
        if event == "token":
            text.append(data.get("text", ""))
        elif event == "works":
            run["recommended_work_ids"] = [w["workId"] for w in sorted(data["recommendedWorks"], key=lambda w: w["rank"])]
            run["candidate_work_ids"] = data["candidateWorkIds"]
            run["pipeline_version"] = data.get("pipelineVersion")
        elif event == "done":
            run["status"] = data["status"]
            run["elapsed_ms"] = data.get("elapsedMs")
            run["usage"] = data.get("usage", [])
        elif event == "error":
            run["error_code"] = data["code"]
            run["usage"] = data.get("usage", [])
    return CaseRun.model_validate({**run, "text": "".join(text)})


def request_body(case, target: Target, index: int, question: str | None = None,
                 context: dict | None = None) -> dict:
    body = {
        "question": question if question is not None else case.question,
        "policy": case.policy.model_dump(mode="json", by_alias=True),
        "context": context if context is not None else case.context.model_dump(mode="json", by_alias=True),
    }
    if not target.full_request:
        return body
    full = SearchStreamRequest.model_validate({"chatId": 0, "messageId": index + 1, "userId": 0, **body})
    return full.model_dump(mode="json", by_alias=True)


def with_turn(context: dict, question: str, run: CaseRun) -> dict:
    """앞 턴 결과를 맥락에 붙인다. Spring 이 실제 대화에서 넘기는 모양과 같게 (turns · shownWorkIds)."""
    turns = [*context.get("turns", []), {"role": "user", "text": question, "workIds": []},
             {"role": "assistant", "text": run.text, "workIds": run.recommended_work_ids}][-25:]
    shown = list(dict.fromkeys([*context.get("shownWorkIds", []), *run.recommended_work_ids]))
    return {**context, "turns": turns, "shownWorkIds": shown}


def send(client: httpx.Client, target: Target, index: int, case, question: str, context: dict,
         trace_id: str) -> CaseRun:
    # 서버 로그에서 평가 요청을 실제 사용자 요청과 나눠 보도록 traceId 를 eval- 로 시작한다
    with client.stream("POST", target.path, json=request_body(case, target, index, question, context),
                       headers={"X-Trace-Id": trace_id}) as resp:
        resp.raise_for_status()
        return collect(case.question_id, parse_sse(resp.iter_lines()))


def run_one(client: httpx.Client, target: Target, index: int, case) -> CaseRun:
    """앞 턴(prior_questions)이 있으면 차례로 보내 맥락을 만든 뒤 본 질문을 보낸다."""
    question_id = case.question_id
    context = case.context.model_dump(mode="json", by_alias=True)
    shown: list[int] = []
    try:
        for k, prior in enumerate(getattr(case, "prior_questions", [])):
            prior_run = send(client, target, index, case, prior, context, f"eval-{question_id}-p{k + 1}")
            if prior_run.error_code is not None or prior_run.status is None:
                # 앞 턴이 실패하면 맥락이 달라져 본 질문 결과를 믿을 수 없다
                print(f"{question_id}: 앞 턴 {k + 1} 실패 {prior_run.error_code}", file=sys.stderr)
                return CaseRun(question_id=question_id, error_code=prior_run.error_code or ErrorCode.INTERNAL,
                               prior_work_ids=shown)
            context = with_turn(context, prior, prior_run)
            shown = list(dict.fromkeys([*shown, *prior_run.recommended_work_ids]))
        run = send(client, target, index, case, case.question, context, f"eval-{question_id}")
        return run.model_copy(update={"prior_work_ids": shown})
    except httpx.TimeoutException as e:
        print(f"{question_id}: 시간 초과 {type(e).__name__}", file=sys.stderr)
        return CaseRun(question_id=question_id, error_code=ErrorCode.TIMEOUT, prior_work_ids=shown)
    except Exception as e:  # 실호출이라 어떤 오류가 나도 이 질문만 실패로 남기고 다음 질문을 보낸다
        print(f"{question_id}: {type(e).__name__} {e}", file=sys.stderr)
        return CaseRun(question_id=question_id, error_code=ErrorCode.INTERNAL, prior_work_ids=shown)


def done_ids(path: Path) -> set[str]:
    if not path.exists():
        return set()
    with path.open(encoding="utf-8") as f:
        return {json.loads(line)["questionId"] for line in f if line.strip()}


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--cases", type=Path, required=True)
    p.add_argument("--base-url", required=True, help="spring 이면 dev BE 주소, internal 이면 AI 서버 주소")
    p.add_argument("--target", choices=list(TARGETS), default="spring")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--resume", action="store_true", help="--out 에 이미 있는 질문은 건너뛰고 이어서 쓴다")
    p.add_argument("--workers", type=int, default=2, help="동시에 보낼 질문 수. 비용 · 한도를 보고 정한다")
    p.add_argument("--timeout", type=float, default=130.0, help="질문 하나 시간 제한(초). Spring 테스터 API 는 120초")
    args = p.parse_args(argv)

    target = TARGETS[args.target]
    token = os.environ.get(target.token_env)
    pending_id = os.environ.get("STORIX_TESTER_PENDING_ID") if not target.full_request else None
    if not token and not pending_id:
        need = target.token_env if target.full_request else f"STORIX_TESTER_PENDING_ID (또는 {target.token_env})"
        p.error(f"{need} 가 필요하다 (.env 에 넣고 uv run --env-file .env)")
    auth = TesterLogin(args.base_url, pending_id, timeout=10.0) if not token else None
    if auth is not None:
        try:
            auth.token()  # 시작 때 한 번 로그인해서 pendingId 가 틀리면 질문을 보내기 전에 멈춘다
        except httpx.HTTPError as e:
            p.error(f"테스터 로그인 실패: {type(e).__name__}")
    _, cases = load_cases(args.cases)
    skip = done_ids(args.out) if args.resume else set()
    todo = [(i, c) for i, c in enumerate(cases) if c.question_id not in skip]
    print(f"질문 {len(cases)}개 중 {len(todo)}개 보냄 → {args.target}", file=sys.stderr)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    lock = threading.Lock()
    errors = 0
    with args.out.open("a" if args.resume else "w", encoding="utf-8") as out, \
            httpx.Client(base_url=args.base_url, headers=target.headers(token) if token else {},
                         auth=auth, timeout=args.timeout) as client, \
            ThreadPoolExecutor(args.workers) as pool:
        futures = [pool.submit(run_one, client, target, i, c) for i, c in todo]
        for n, fut in enumerate(as_completed(futures), 1):
            run = fut.result()
            with lock:  # 질문 하나 끝날 때마다 바로 기록해서 중간에 멈춰도 결과가 남게
                out.write(run.model_dump_json(by_alias=True) + "\n")
                out.flush()
            errors += run.error_code is not None
            if n % 10 == 0:
                print(f"[{n}/{len(todo)}] 오류 {errors}", file=sys.stderr)
    print(f"{len(todo)}건 → {args.out} (오류 {errors})", file=sys.stderr)


if __name__ == "__main__":
    main()
