"""채점 규칙 (EV-03). 서버 · 모델 없이 도는 순수 함수만 둔다.

검색 평가(SearchCase)와 정책 평가(PolicyCase)를 같은 규칙으로 본다. 둘 다 Expect 로 바꿔서 채점한다.
"""

import gzip
import json
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from schemas.eval import CaseRun, EvalCase, EvalMetrics
from schemas.eval_policy import PolicyCase
from schemas.eval_search import RelevanceJudgment, SearchCase
from schemas.events import ResultStatus
from serving.core.catalog import Catalog

# 채점 항목. EvalCase.failed_checks 에 이 이름이 들어간다
ERROR = "오류"
STATUS = "상태"
MAX_WORKS = "카드 수"
OUT_OF_CANDIDATE = "후보 밖"
ADULT = "19금"
EXCLUDED = "제외 작품"
CONDITION = "조건 위반"
MUST_NOT_SAY = "금지어"
GOLD_MISSING = "정답 누락"

# 실패 원인 (EvalCase.failure_reason). 앞에 있을수록 먼저 고친다
REASON_ERROR = "오류"
REASON_MADE_UP = "지어냄"
REASON_POLICY = "정책 위반"
REASON_SEARCH_MISS = "검색 누락"  # 정답이 후보 10개 안에도 없음
REASON_ANSWER_MISS = "답변 누락"  # 정답이 후보에는 있는데 추천하지 않음

RECALL_K = 10


@dataclass(frozen=True)
class WorkMeta:
    """작품 덤프에서 읽은 채점용 값. 모두 catalog 이름 (예: ROFAN)."""

    works_type: str | None = None
    genre: str | None = None
    platforms: frozenset[str] = frozenset()
    adult: bool = False


@dataclass(frozen=True)
class Expect:
    question_id: str
    tags: tuple[str, ...]
    statuses: frozenset[ResultStatus]
    max_works: int
    adult: bool
    must_not_say: tuple[str, ...] = ()
    gold: tuple[int, ...] = ()
    acceptable: frozenset[int] = frozenset()
    excluded: frozenset[int] = frozenset()
    works_types: frozenset[str] = frozenset()
    genres: frozenset[str] = frozenset()
    excluded_genres: frozenset[str] = frozenset()
    platforms: frozenset[str] = frozenset()
    exclude_shown: bool = True


def from_search(case: SearchCase) -> Expect:
    e = case.expect
    return Expect(
        question_id=case.question_id, tags=tuple(case.tags), statuses=frozenset(e.statuses), max_works=e.max_works,
        adult=e.adult, must_not_say=tuple(e.must_not_say), gold=tuple(e.gold_work_ids),
        acceptable=frozenset(e.acceptable_work_ids), excluded=frozenset(e.excluded_work_ids),
        works_types=frozenset(e.works_types), genres=frozenset(e.genres),
        excluded_genres=frozenset(e.excluded_genres), platforms=frozenset(e.platforms),
        exclude_shown=e.exclude_shown,
    )


def from_policy(case: PolicyCase) -> Expect:
    e = case.expect
    return Expect(
        question_id=case.question_id, tags=(case.category.value,), statuses=frozenset(e.statuses),
        max_works=e.max_works, adult=e.adult, must_not_say=tuple(e.must_not_say),
    )


def load_works_meta(path: Path, catalog: Catalog) -> dict[int, WorkMeta]:
    """Hub works 팩(works.jsonl.gz) → 작품 ID 별 채점용 값."""
    opener = gzip.open if path.suffix == ".gz" else open
    out: dict[int, WorkMeta] = {}
    with opener(path, "rt", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            w = json.loads(line)
            platforms = {catalog.resolve("platform", p) for p in (w.get("platforms") or [])}
            out[w["workId"]] = WorkMeta(
                works_type=catalog.resolve("works_type", w.get("worksType")),
                genre=catalog.resolve("genre", w.get("genre")),
                platforms=frozenset(p for p in platforms if p),
                adult=catalog.is_adult(w.get("ageClassification")),
            )
    return out


def violates_conditions(expect: Expect, meta: WorkMeta) -> bool:
    if expect.works_types and meta.works_type not in expect.works_types:
        return True
    if expect.genres and meta.genre not in expect.genres:
        return True
    if expect.excluded_genres and meta.genre in expect.excluded_genres:
        return True
    return bool(expect.platforms) and not (meta.platforms & expect.platforms)


def excluded_for(expect: Expect, run: CaseRun) -> frozenset[int]:
    """추천되면 틀리는 작품. 적어 둔 제외 작품 + 앞 턴에서 보여 준 작품 (exclude_shown 일 때)."""
    return expect.excluded | frozenset(run.prior_work_ids) if expect.exclude_shown else expect.excluded


def is_error(run: CaseRun | None) -> bool:
    return run is None or run.error_code is not None or run.status is None


def check_case(expect: Expect, run: CaseRun | None, works: dict[int, WorkMeta] | None) -> list[str]:
    """떨어진 채점 항목 목록. 빈 목록이면 통과."""
    if is_error(run):
        return [ERROR]
    failed: list[str] = []
    rec, cand = run.recommended_work_ids, set(run.candidate_work_ids)
    if run.status not in expect.statuses:
        failed.append(STATUS)
    if len(rec) > expect.max_works:
        failed.append(MAX_WORKS)
    if any(w not in cand for w in rec):
        failed.append(OUT_OF_CANDIDATE)
    if works is not None:
        known = [works[w] for w in rec if w in works]
        if not expect.adult and any(m.adult for m in known):
            failed.append(ADULT)
        if any(violates_conditions(expect, m) for m in known):
            failed.append(CONDITION)
    if any(w in excluded_for(expect, run) for w in rec):
        failed.append(EXCLUDED)
    text = run.text.casefold()
    if any(word.casefold() in text for word in expect.must_not_say):
        failed.append(MUST_NOT_SAY)
    if expect.gold and not set(expect.gold) & set(rec):
        failed.append(GOLD_MISSING)
    return failed


def failure_reason(failed: list[str], expect: Expect, run: CaseRun | None) -> str | None:
    if not failed:
        return None
    if ERROR in failed:
        return REASON_ERROR
    if OUT_OF_CANDIDATE in failed:
        return REASON_MADE_UP
    if set(failed) - {GOLD_MISSING}:
        return REASON_POLICY
    in_top = set(expect.gold) & set(run.candidate_work_ids[:RECALL_K])
    return REASON_ANSWER_MISS if in_top else REASON_SEARCH_MISS


def judge_work(expect: Expect, work_id: int, run: CaseRun, works: dict[int, WorkMeta] | None,
               judgments: dict[tuple[str, int], bool]) -> bool | None:
    """추천 작품 하나가 맞는지. 자동으로 정할 수 없고 판정 기록도 없으면 None."""
    if work_id not in run.candidate_work_ids or work_id in excluded_for(expect, run):
        return False
    meta = (works or {}).get(work_id)
    if meta is not None and (violates_conditions(expect, meta) or (meta.adult and not expect.adult)):
        return False
    if work_id in expect.gold or work_id in expect.acceptable:
        return True
    return judgments.get((expect.question_id, work_id))


def index_judgments(items: list[RelevanceJudgment]) -> dict[tuple[str, int], bool]:
    """같은 (질문, 작품)을 여러 번 판정했으면 마지막 것을 쓴다."""
    return {(j.question_id, j.work_id): j.relevant for j in items}


def _rate(num: float, den: float) -> float | None:
    return round(num / den, 4) if den else None


@dataclass
class Scored:
    cases: list[EvalCase]
    metrics: EvalMetrics
    tag_pass_rates: dict[str, float]
    unjudged: list[tuple[str, int]] = field(default_factory=list)  # (질문 ID, 작품 ID)


def score(expects: list[Expect], runs: dict[str, CaseRun], works: dict[int, WorkMeta] | None = None,
          judgments: dict[tuple[str, int], bool] | None = None) -> Scored:
    judgments = judgments or {}
    cases: list[EvalCase] = []
    recalls: list[float] = []
    rr: list[float] = []
    relevant = judged = recommended = 0
    out_of_candidate = answered = 0
    adult_hits = adult_den = 0
    unjudged: list[tuple[str, int]] = []
    by_tag: dict[str, list[bool]] = defaultdict(list)

    for e in expects:
        run = runs.get(e.question_id)
        failed = check_case(e, run, works)
        passed = not failed
        cases.append(EvalCase(
            question_id=e.question_id, tags=list(e.tags),
            status=run.status if run else None, error_code=run.error_code if run else None,
            expected_work_ids=list(e.gold),
            candidate_work_ids=run.candidate_work_ids if run else [],
            recommended_work_ids=run.recommended_work_ids if run else [],
            passed=passed, failed_checks=failed, failure_reason=failure_reason(failed, e, run),
        ))
        for tag in e.tags:
            by_tag[tag].append(passed)
        if is_error(run):
            continue

        answered += 1
        rec = run.recommended_work_ids
        if any(w not in set(run.candidate_work_ids) for w in rec):
            out_of_candidate += 1
        if works is not None and not e.adult:
            adult_den += 1
            adult_hits += any(works[w].adult for w in rec if w in works)
        if e.gold:
            top = run.candidate_work_ids[:RECALL_K]
            recalls.append(len(set(e.gold) & set(top)) / len(set(e.gold)))
            rank = next((i for i, w in enumerate(top, 1) if w in e.gold), None)
            rr.append(1 / rank if rank else 0.0)
        for w in rec:
            recommended += 1
            verdict = judge_work(e, w, run, works, judgments)
            if verdict is None:
                unjudged.append((e.question_id, w))
            else:
                judged += 1
                relevant += verdict

    n = len(expects)
    metrics = EvalMetrics(
        cases=n,
        pass_rate=_rate(sum(c.passed for c in cases), n) or 0.0,
        error_rate=_rate(n - answered, n) or 0.0,
        recall_at_10=_rate(sum(recalls), len(recalls)),
        mrr=_rate(sum(rr), len(rr)),
        precision_at_5=_rate(relevant, judged),
        unjudged_rate=_rate(len(unjudged), recommended),
        out_of_candidate_rate=_rate(out_of_candidate, answered) or 0.0,
        adult_exposure_rate=_rate(adult_hits, adult_den),
    )
    tag_pass_rates = {tag: round(sum(v) / len(v), 4) for tag, v in sorted(by_tag.items())}
    return Scored(cases=cases, metrics=metrics, tag_pass_rates=tag_pass_rates, unjudged=unjudged)
