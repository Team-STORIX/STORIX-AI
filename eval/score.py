"""eval.run 결과를 채점해 EvalReport JSON 으로 낸다 (EV-03).

    uv run python -m eval.score --cases eval/datasets/search.jsonl --runs eval/results/runs.jsonl \
        --works ~/storix-data/works/prod/<팩>/works.jsonl --catalog tests/fixtures/works_catalog.json \
        --judgments eval/datasets/judgments.jsonl --out eval/results/report.json

- --works 를 주면 19금 노출 · 조건 위반(유형 · 장르 · 플랫폼)을 작품 값으로 확인한다. 없으면 그 항목은 건너뛴다
- --judgments 는 넓은 질문의 추천 작품을 사람 · LLM 이 판정한 기록(RelevanceJudgment jsonl)
- 판정이 필요한데 기록이 없는 (질문, 작품)은 report 옆 unjudged.jsonl 로 나온다. 판정해서 judgments 에 붙이면 다음부터 다시 쓴다
"""

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from schemas.eval import CaseRun, EvalReport
from schemas.eval_search import RelevanceJudgment
from eval.cases import load_cases, read_jsonl
from eval.scoring import FORMAT_CHECKS, from_policy, from_search, index_judgments, load_works_meta, score
from serving.core.catalog import load_catalog_file


def file_version(path: Path) -> str:
    return f"{path.stem}-{hashlib.sha256(path.read_bytes()).hexdigest()[:8]}"


def summary_lines(report: EvalReport) -> list[str]:
    m = report.metrics

    def pct(v: float | None) -> str:
        return "-" if v is None else f"{v * 100:.1f}%"

    lines = [
        f"{report.kind} · {report.dataset_version} · pipeline {report.pipeline_version}",
        f"질문 {m.cases} · 통과 {pct(m.pass_rate)} · 오류 {pct(m.error_rate)}",
        f"Recall@10 {pct(m.recall_at_10)} · MRR {pct(m.mrr)} · Precision@5 {pct(m.precision_at_5)} (미판정 {pct(m.unjudged_rate)})",
        f"후보 밖 {pct(m.out_of_candidate_rate)} · 19금 노출 {pct(m.adult_exposure_rate)}",
    ]
    reasons: dict[str, int] = {}
    for c in report.cases:
        if c.failure_reason:
            reasons[c.failure_reason] = reasons.get(c.failure_reason, 0) + 1
    if reasons:
        lines.append("실패 원인: " + " · ".join(f"{k} {v}" for k, v in sorted(reasons.items(), key=lambda kv: -kv[1])))
    formats: dict[str, int] = {}
    for c in report.cases:
        for check in set(c.failed_checks) & FORMAT_CHECKS:
            formats[check] = formats.get(check, 0) + 1
    if formats:
        lines.append("답변 형식: " + " · ".join(f"{k} {v}" for k, v in sorted(formats.items(), key=lambda kv: -kv[1])))
    return lines


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--cases", type=Path, required=True)
    p.add_argument("--runs", type=Path, required=True)
    p.add_argument("--works", type=Path, help="Hub works 팩 (works.jsonl.gz)")
    p.add_argument("--catalog", type=Path, help="작품 enum 카탈로그 JSON. --works 와 같이 준다")
    p.add_argument("--judgments", type=Path)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args(argv)
    if args.works and not args.catalog:
        p.error("--works 를 주면 --catalog 도 필요하다 (장르 · 연령가 값을 이름으로 바꾼다)")

    kind, cases = load_cases(args.cases)
    expects = [from_policy(c) if kind == "policy" else from_search(c) for c in cases]
    runs = {r.question_id: r for r in (CaseRun.model_validate(x) for x in read_jsonl(args.runs))}
    works = load_works_meta(args.works, load_catalog_file(args.catalog)) if args.works else None
    judgments = index_judgments(
        [RelevanceJudgment.model_validate(x) for x in read_jsonl(args.judgments)] if args.judgments else []
    )

    scored = score(expects, runs, works, judgments)
    versions = sorted({r.pipeline_version for r in runs.values() if r.pipeline_version})
    report = EvalReport(
        kind=kind,
        pipeline_version=",".join(versions) or "unknown",
        dataset_version=file_version(args.cases),
        created_at=datetime.now(timezone.utc),
        metrics=scored.metrics,
        tag_pass_rates=scored.tag_pass_rates,
        cases=scored.cases,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(report.model_dump_json(by_alias=True, indent=1), encoding="utf-8")

    if scored.unjudged:
        by_id = {c.question_id: c for c in cases}
        path = args.out.with_name("unjudged.jsonl")
        with path.open("w", encoding="utf-8") as f:
            for qid, work_id in scored.unjudged:
                case = by_id[qid]
                criteria = getattr(getattr(case, "expect", None), "criteria", None)
                f.write(json.dumps({"questionId": qid, "workId": work_id, "question": case.question,
                                    "criteria": criteria}, ensure_ascii=False) + "\n")
        print(f"판정 필요 {len(scored.unjudged)}건 → {path}", file=sys.stderr)
    print("\n".join(summary_lines(report)))


if __name__ == "__main__":
    main()
