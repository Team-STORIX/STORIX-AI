"""추천 작품 판정을 Claude 로 먼저 매긴다 (채점기준 C09). 사람은 그중 일부만 검수한다.

    uv run --env-file .env python -m eval.judge --unjudged eval/results/unjudged.jsonl \
        --works ~/storix-data/works/prod/<팩>/works.jsonl --out eval/datasets/judgments.jsonl

- 입력: eval.score 가 낸 unjudged.jsonl (질문 · 작품 쌍과 작품 내용 기준)
- 질문 하나에 걸린 작품들을 한 번에 판정한다. 보는 것은 작품의 유형 · 장르 · 해시태그 · 설명뿐 (지금 AI 도 이것만 본다)
- O → relevant true, X → false, 모름 → 기록하지 않고 개수만 알려 준다 (Precision@5 에서 빠짐)
- 결과는 --out 에 이어 붙인다 (by = llm:<모델>). 같은 (질문, 작품)을 사람이 다시 판정하면 뒤에 붙은 것이 쓰인다
- ANTHROPIC_API_KEY 가 필요하고 호출 비용이 든다. 처음 한 번은 사람 판정과 일치율을 보고 쓴다 (기준표 '판정 기준' 시트)
"""

import argparse
import json
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Literal

import anthropic
from pydantic import BaseModel, Field

from eval.cases import read_jsonl
from schemas.eval_search import RelevanceJudgment

SYSTEM = """너는 웹툰 · 웹소설 작품 검색의 평가자다. 사용자 질문과 '작품 내용 기준' 한 줄을 보고, 추천된 작품마다 기준을 만족하는지 판정한다.

판정
- O: 작품의 유형 · 장르 · 해시태그 · 설명만 보고 기준을 만족한다고 확인된다
- X: 기준과 어긋나거나 기준의 핵심이 빠졌다 (예: 회귀 복수물인데 복수가 없음)
- 모름: 설명이 너무 짧거나 기준 내용이 설명에 아예 언급되지 않아 판단할 수 없다

쓰지 않는 것
- 제목으로 아는 내용, 작품 본문 지식, 다른 사이트 정보, 재미 · 인기. 주어진 정보에 없는 것은 없는 것으로 본다

근거는 판정마다 한 문장, 주어진 정보에서 확인한 것만 쓴다."""


class Verdict(BaseModel):
    work_id: int
    verdict: Literal["O", "X", "모름"]
    reason: str = Field(description="판정 근거 한 문장")


class Verdicts(BaseModel):
    verdicts: list[Verdict]


def load_works(path: Path) -> dict[int, dict]:
    return {w["workId"]: w for w in read_jsonl(path)}


def user_message(question: str, criteria: str | None, works: list[dict]) -> str:
    lines = [f"[질문] {question}", f"[작품 내용 기준] {criteria or '(없음: 질문 자체를 기준으로)'}", "", "[추천된 작품]"]
    for w in works:
        tags = ", ".join(w.get("hashtags") or []) or "-"
        lines.append(f"- workId={w['workId']} | {w.get('worksType') or '-'} | 장르 {w.get('genre') or '-'} | 해시태그 {tags}")
        lines.append(f"  {(w.get('description') or '').strip() or '(설명 없음)'}")
    return "\n".join(lines)


def judge_question(client: anthropic.Anthropic, model: str, question: str, criteria: str | None,
                   works: list[dict]) -> Verdicts | None:
    response = client.beta.messages.parse(
        model=model,
        max_tokens=16000,
        system=SYSTEM,
        output_config={"effort": "low"},
        messages=[{"role": "user", "content": user_message(question, criteria, works)}],
        output_format=Verdicts,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )
    if response.stop_reason == "refusal":
        return None
    return response.parsed_output


def to_judgments(question_id: str, result: Verdicts, asked: set[int], by: str) -> tuple[list[RelevanceJudgment], int]:
    """O · X 만 기록한다. 묻지 않은 작품 ID 는 버린다. 반환: (판정, 모름 개수)"""
    out, unknown = [], 0
    for v in result.verdicts:
        if v.work_id not in asked:
            continue
        if v.verdict == "모름":
            unknown += 1
            continue
        out.append(RelevanceJudgment(question_id=question_id, work_id=v.work_id, relevant=v.verdict == "O",
                                     by=by, note=v.reason))
    return out, unknown


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--unjudged", type=Path, required=True)
    p.add_argument("--works", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--model", default="claude-opus-5-5")
    p.add_argument("--workers", type=int, default=4)
    args = p.parse_args(argv)

    works = load_works(args.works.expanduser())
    groups: dict[str, dict] = defaultdict(lambda: {"work_ids": []})
    for row in read_jsonl(args.unjudged):
        g = groups[row["questionId"]]
        g["question"], g["criteria"] = row["question"], row.get("criteria")
        if row["workId"] in works:
            g["work_ids"].append(row["workId"])
    by = f"llm:{args.model}"
    client = anthropic.Anthropic()
    written = unknown = failed = 0
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("a", encoding="utf-8") as out, ThreadPoolExecutor(args.workers) as pool:
        futures = {pool.submit(judge_question, client, args.model, g["question"], g["criteria"],
                               [works[w] for w in g["work_ids"]]): (qid, g) for qid, g in groups.items() if g["work_ids"]}
        for fut in as_completed(futures):
            qid, g = futures[fut]
            try:
                result = fut.result()
            except anthropic.APIError as e:
                failed += 1
                print(f"{qid}: 판정 실패 {type(e).__name__}", file=sys.stderr)
                continue
            if result is None:
                failed += 1
                continue
            items, n_unknown = to_judgments(qid, result, set(g["work_ids"]), by)
            unknown += n_unknown
            for j in items:
                out.write(j.model_dump_json(by_alias=True) + "\n")
            written += len(items)
            out.flush()
    print(f"질문 {len(futures)}개 · 판정 {written} · 모름 {unknown} · 실패 {failed} → {args.out}", file=sys.stderr)


if __name__ == "__main__":
    main()
