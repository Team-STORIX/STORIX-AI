"""작품에서 거꾸로 만든 '작품 찾기' 질문 (known-item).

작품을 하나 고르고, 제목은 기억 안 나지만 내용은 기억하는 독자가 칠 질문을 Claude 가 쓴다.
정답이 그 작품 하나로 정해져서 사람이 정답을 채우지 않아도 채점된다.

    uv run --group embedding python -m eval.embedding.make_queries \
        --works ~/storix-data/works/prod/<팩>/works.jsonl --out eval/datasets/embedding/queries.jsonl --n 150

ANTHROPIC_API_KEY 가 필요하다. 이미 만든 작품은 건너뛰어서 중간에 끊겨도 다시 돌리면 이어서 만든다.
결과 파일은 평가 세트 원본이라 커밋하지 않는다 (eval/datasets/ 는 .gitignore).
"""

import argparse
import json
import random
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Literal

import anthropic
from pydantic import BaseModel, Field

from eval.embedding.works import load_works, usable

SYSTEM = """너는 웹툰 · 웹소설 독자가 AI 작품 검색 창에 칠 법한 질문을 쓴다.
작품 정보를 보고, 제목은 기억나지 않지만 내용은 기억하는 독자가 이 작품을 찾으려고 칠 질문을 만든다.

지킬 것
- 제목 · 등장인물 이름 · 작가 이름 · 지명이나 조직 같은 고유명사를 쓰지 않는다
- 작품 설명 문장을 그대로 옮기지 않는다. 독자가 기억나는 대로 자기 말로 바꿔 쓴다
- 이 작품을 다른 작품과 구별할 수 있는 핵심 설정 · 사건 1~2개를 담는다
- 설명 · 태그에 없는 내용을 지어내지 않는다
- 질문 하나는 15~60자

두 개를 쓴다
- 정상: 맞춤법과 띄어쓰기를 지킨 자연스러운 문장
- 대충: 띄어쓰기 생략 · 구어체 · 줄임말 · 가벼운 오타 중 1~2개를 섞은 문장

설명이 너무 짧거나 정보가 없어서 이 작품을 가리키는 질문을 만들 수 없으면 skip 을 true 로 하고 queries 는 비운다."""


class GeneratedQuery(BaseModel):
    style: Literal["정상", "대충"]
    text: str = Field(description="독자가 칠 질문")


class Generated(BaseModel):
    skip: bool
    queries: list[GeneratedQuery]


def work_prompt(work: dict) -> str:
    tags = ", ".join(work.get("hashtags") or []) or "없음"
    return (
        f"장르: {work.get('genre') or '-'}\n작품 유형: {work.get('worksType') or '-'}\n"
        f"해시태그: {tags}\n설명:\n{(work.get('description') or '').strip()}"
    )


def sample_works(works: list[dict], n: int, min_desc: int, seed: int) -> list[dict]:
    """장르마다 번갈아 뽑아서 한 장르에 몰리지 않게 한다. 장르 값은 덤프에 있는 값을 그대로 쓴다."""
    by_genre: dict[str, list[dict]] = defaultdict(list)
    for w in works:
        if usable(w, min_desc):
            by_genre[w.get("genre") or "-"].append(w)
    rng = random.Random(seed)
    for group in by_genre.values():
        rng.shuffle(group)
    picked: list[dict] = []
    while len(picked) < n and any(by_genre.values()):
        for genre in sorted(by_genre):
            if by_genre[genre] and len(picked) < n:
                picked.append(by_genre[genre].pop())
    return picked


def generate(client: anthropic.Anthropic, model: str, work: dict) -> Generated | None:
    # 안전 분류기가 거절하면 서버가 다른 모델로 다시 돌린다 (fallbacks). 그래도 거절이면 그 작품은 건너뛴다
    response = client.beta.messages.parse(
        model=model,
        max_tokens=16000,
        system=SYSTEM,
        output_config={"effort": "low"},
        messages=[{"role": "user", "content": work_prompt(work)}],
        output_format=Generated,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )
    if response.stop_reason == "refusal":
        return None
    return response.parsed_output


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--works", type=Path, required=True, help="works.jsonl(.gz) 덤프")
    p.add_argument("--out", type=Path, default=Path("eval/datasets/embedding/queries.jsonl"))
    p.add_argument("--n", type=int, default=150, help="질문을 만들 작품 수")
    p.add_argument("--min-desc", type=int, default=80, help="설명이 이 글자 수보다 짧은 작품은 빼기")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--model", default="claude-opus-5-5")
    p.add_argument("--workers", type=int, default=4)
    args = p.parse_args(argv)

    works = sample_works(load_works(args.works), args.n, args.min_desc, args.seed)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    done: set[int] = set()
    if args.out.exists():
        with args.out.open(encoding="utf-8") as f:
            done = {json.loads(line)["target_work_ids"][0] for line in f if line.strip()}
    todo = [w for w in works if w["workId"] not in done]
    print(f"작품 {len(works)}개 중 {len(todo)}개 새로 만듦 (모델 {args.model})", file=sys.stderr)

    client = anthropic.Anthropic()
    skipped = failed = 0
    with args.out.open("a", encoding="utf-8") as out, ThreadPoolExecutor(args.workers) as pool:
        futures = {pool.submit(generate, client, args.model, w): w for w in todo}
        for i, fut in enumerate(as_completed(futures), 1):
            work = futures[fut]
            try:
                result = fut.result()
            except anthropic.APIError as e:
                failed += 1
                print(f"[{i}/{len(todo)}] 작품 {work['workId']} 실패: {type(e).__name__}", file=sys.stderr)
                continue
            if result is None or result.skip or not result.queries:
                skipped += 1
                continue
            for q in result.queries:
                row = {
                    "id": f"K{work['workId']}-{'n' if q.style == '정상' else 'r'}",
                    "kind": "known_item",
                    "style": q.style,
                    "query": q.text.strip(),
                    "target_work_ids": [work["workId"]],
                    "generated_by": args.model,
                }
                out.write(json.dumps(row, ensure_ascii=False) + "\n")
            out.flush()
            if i % 10 == 0:
                print(f"[{i}/{len(todo)}]", file=sys.stderr)
    print(f"끝. 건너뜀 {skipped} · 실패 {failed} → {args.out}", file=sys.stderr)


if __name__ == "__main__":
    main()
