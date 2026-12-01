"""작품 덤프 읽기와 비교용 embed_text.

덤프는 Hub 의 works 팩(`prod/data/works/<팩>/works.jsonl.gz`) 형식이다. 한 줄에 작품 하나:
workId · title · worksType · genre · description · hashtags · platforms · nicknames ...

embed_text 는 모델끼리 비교하려고 고정한 임시 규칙(v0)이다. 실제 규칙은 AI-04b 에서 정한다.
"""

import gzip
import hashlib
import json
import random
from pathlib import Path


def load_works(path: Path) -> list[dict]:
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def embed_text_v0(work: dict) -> str:
    """장르 · 작품 유형 · 해시태그 · 설명. 제목은 넣지 않는다 (제목 검색은 BM25 몫)."""
    head = " · ".join(v for v in (work.get("genre"), work.get("worksType")) if v)
    tags = " ".join(f"#{t}" for t in (work.get("hashtags") or []))
    desc = (work.get("description") or "").strip()
    return "\n".join(part for part in (head, tags, desc) if part)


def usable(work: dict, min_desc: int = 0) -> bool:
    return len((work.get("description") or "").strip()) >= min_desc


def build_corpus(works: list[dict], must_include: set[int], size: int | None, seed: int) -> list[dict]:
    """정답 작품은 꼭 넣고, 나머지는 무작위로 채운다. size 가 없으면 전부."""
    pool = [w for w in works if usable(w, 1)]
    if size is None or size >= len(pool):
        return sorted(pool, key=lambda w: w["workId"])
    kept = [w for w in pool if w["workId"] in must_include]
    rest = [w for w in pool if w["workId"] not in must_include]
    random.Random(seed).shuffle(rest)
    return sorted(kept + rest[: max(0, size - len(kept))], key=lambda w: w["workId"])


def corpus_hash(texts: list[str]) -> str:
    h = hashlib.sha256()
    for t in texts:
        h.update(t.encode("utf-8"))
        h.update(b"\0")
    return h.hexdigest()[:12]
