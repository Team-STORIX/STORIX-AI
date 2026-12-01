"""평가 질문을 AI 서버에 보내 결과를 모은다 (EV-03).

    STORIX_AI_INTERNAL_TOKEN=... uv run python -m eval.run \
        --cases eval/datasets/search.jsonl --base-url http://localhost:8090 --out eval/results/runs.jsonl

Spring 을 거치지 않고 POST /internal/search/stream 을 바로 부른다. SearchCase · PolicyCase 둘 다 받는다.
결과(CaseRun jsonl)는 eval.score 로 채점한다. 결과에 질문 원본이 들어 있으니 커밋하지 않는다.
"""

import argparse
import json
import os
import sys
from collections.abc import Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

from schemas.eval import CaseRun
from schemas.events import ErrorCode
from schemas.search import SearchStreamRequest
from eval.cases import load_cases

STREAM_PATH = "/internal/search/stream"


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


def run_one(client: httpx.Client, index: int, question_id: str, request: dict) -> CaseRun:
    body = SearchStreamRequest.model_validate({"chatId": 0, "messageId": index + 1, "userId": 0, **request})
    try:
        # 서버 로그에서 평가 요청을 실제 사용자 요청과 나눠 보도록 traceId 를 eval- 로 시작한다
        headers = {"X-Trace-Id": f"eval-{question_id}"}
        with client.stream("POST", STREAM_PATH, json=body.model_dump(mode="json", by_alias=True),
                           headers=headers) as resp:
            resp.raise_for_status()
            return collect(question_id, parse_sse(resp.iter_lines()))
    except (httpx.HTTPError, json.JSONDecodeError) as e:
        print(f"{question_id}: {type(e).__name__} {e}", file=sys.stderr)
        code = ErrorCode.TIMEOUT if isinstance(e, httpx.TimeoutException) else ErrorCode.INTERNAL
        return CaseRun(question_id=question_id, error_code=code)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--cases", type=Path, required=True)
    p.add_argument("--base-url", default="http://localhost:8090")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--workers", type=int, default=2, help="동시에 보낼 질문 수. 비용 · 한도를 보고 정한다")
    p.add_argument("--timeout", type=float, default=90.0)
    args = p.parse_args(argv)

    token = os.environ.get("STORIX_AI_INTERNAL_TOKEN")
    if not token:
        p.error("STORIX_AI_INTERNAL_TOKEN 이 필요하다")
    _, cases = load_cases(args.cases)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with httpx.Client(base_url=args.base_url, headers={"X-Internal-Token": token}, timeout=args.timeout) as client:
        with ThreadPoolExecutor(args.workers) as pool:
            runs = list(pool.map(lambda ic: run_one(client, ic[0], ic[1].question_id, request_body(ic[1])),
                                 enumerate(cases)))
    with args.out.open("w", encoding="utf-8") as f:
        for r in runs:
            f.write(r.model_dump_json(by_alias=True) + "\n")
    errors = sum(r.error_code is not None for r in runs)
    print(f"{len(runs)}건 → {args.out} (오류 {errors})", file=sys.stderr)


def request_body(case) -> dict:
    return {
        "question": case.question,
        "policy": case.policy.model_dump(mode="json", by_alias=True),
        "context": case.context.model_dump(mode="json", by_alias=True),
    }


if __name__ == "__main__":
    main()
