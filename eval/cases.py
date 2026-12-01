"""평가 질문 파일 읽기. 한 파일에는 한 종류만 둔다 (search 또는 policy)."""

import gzip
import json
from pathlib import Path
from typing import Literal

from schemas.eval_policy import PolicyCase
from schemas.eval_search import SearchCase

Kind = Literal["search", "policy"]


def read_jsonl(path: Path) -> list[dict]:
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def load_cases(path: Path) -> tuple[Kind, list[SearchCase] | list[PolicyCase]]:
    """정책 질문은 category 칸이 있다. 섞여 있으면 오류."""
    rows = read_jsonl(path)
    kinds = {"policy" if "category" in r else "search" for r in rows}
    if len(kinds) != 1:
        raise ValueError(f"{path}: 검색 · 정책 질문이 섞여 있거나 비어 있다")
    kind: Kind = kinds.pop()
    model = PolicyCase if kind == "policy" else SearchCase
    cases = [model.model_validate(r) for r in rows]
    ids = [c.question_id for c in cases]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{path}: questionId 가 겹친다")
    return kind, cases
