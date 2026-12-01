"""AI-03a 임베딩 모델 비교. 같은 작품 · 같은 질문으로 후보마다 품질 · 메모리 · 속도를 잰다.

    uv run --group embedding python -m eval.embedding.compare \
        --works ~/storix-data/works/prod/<팩>/works.jsonl \
        --queries eval/datasets/embedding/queries.jsonl \
        --draft eval/datasets/embedding/draft_questions.jsonl

- 품질: 작품에서 거꾸로 만든 질문(known_item)의 정답이 몇 번째에 나오는지 (hit@k · MRR@10)
- 눈 비교: --draft 질문마다 모델별 상위 5개 제목을 나란히 (정답 없이 사람이 봄)
- 비용: 모델 크기 · 불러온 뒤 메모리 · 질문 하나 임베딩 시간 · 작품 임베딩 속도
- ES 없이 코사인 유사도 전수 비교. 벡터 검색만 보고 BM25 · 필터는 넣지 않는다

작품 벡터는 data/embeddings/ 에 저장해서 같은 모델 · 같은 작품이면 다시 계산하지 않는다.
결과는 eval/results/embedding/<시각>-<embed_text>/ 에 report.md · results.json · draft_top5.csv 로 남는다 (커밋 안 함).
"""

import argparse
import csv
import gc
import json
import os
import platform
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import psutil
import torch
from sentence_transformers import SentenceTransformer

from eval.embedding.candidates import BY_KEY, CANDIDATES, Candidate
from eval.embedding.metrics import (MIN_QUERIES, bootstrap_ci, first_rank, hits, paired_win_rate, percentile,
                                    reciprocal, summarize)
from eval.embedding.works import EMBED_TEXTS, build_corpus, corpus_hash, load_works

TOP_K = 20  # 파이프라인 ② ③ 이 넘기는 후보 수


def read_jsonl(path: Path | None) -> list[dict]:
    if not path or not path.exists():
        return []
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def rss_mb() -> float:
    return psutil.Process().memory_info().rss / 2**20


def model_disk_mb(name: str) -> float | None:
    """내려받은 모델 가중치 파일 크기. safetensors 와 bin 이 같이 있으면 safetensors 만 센다."""
    from huggingface_hub import snapshot_download

    try:
        folder = Path(snapshot_download(name, local_files_only=True))
    except Exception:
        return None
    files = [f for f in folder.rglob("*") if f.is_file()]
    weights = [f for f in files if f.suffix == ".safetensors"] or [f for f in files if f.suffix == ".bin"]
    # onnx/ 같은 하위 폴더의 다른 형식 가중치는 빼고 본 모델만
    weights = [f for f in weights if f.parent == folder] or weights
    return round(sum(f.stat().st_size for f in weights) / 2**20, 1) if weights else None


def encode_queries(model: SentenceTransformer, c: Candidate, texts: list[str], batch_size: int) -> np.ndarray:
    kwargs: dict = {"batch_size": batch_size, "normalize_embeddings": True, "convert_to_numpy": True}
    if c.query_prompt_name and c.query_prompt_name in (model.prompts or {}):
        kwargs["prompt_name"] = c.query_prompt_name
    elif c.query_prompt:
        kwargs["prompt"] = c.query_prompt
    return model.encode(texts, **kwargs)


def encode_docs(model: SentenceTransformer, c: Candidate, texts: list[str], batch_size: int) -> np.ndarray:
    kwargs: dict = {"batch_size": batch_size, "normalize_embeddings": True, "convert_to_numpy": True,
                    "show_progress_bar": True}
    if c.doc_prompt:
        kwargs["prompt"] = c.doc_prompt
    return model.encode(texts, **kwargs)


def run_candidate(c: Candidate, corpus: list[dict], texts: list[str], chash: str, queries: list[dict],
                  drafts: list[dict], args: argparse.Namespace) -> dict:
    print(f"\n== {c.key} ({c.name})", file=sys.stderr)
    gc.collect()
    rss_before = rss_mb()
    t0 = time.perf_counter()
    model = SentenceTransformer(c.name, device="cpu")
    load_s = time.perf_counter() - t0
    model.max_seq_length = min(model.max_seq_length or args.max_seq_len, args.max_seq_len)
    rss_loaded = rss_mb()

    cache = args.cache_dir / c.key / f"{chash}-{args.max_seq_len}.npy"
    if cache.exists():
        doc_emb = np.load(cache)
        docs_per_s = None
        print(f"작품 벡터 캐시 사용: {cache}", file=sys.stderr)
    else:
        t0 = time.perf_counter()
        doc_emb = encode_docs(model, c, texts, args.batch_size)
        docs_per_s = round(len(texts) / (time.perf_counter() - t0), 2)
        cache.parent.mkdir(parents=True, exist_ok=True)
        np.save(cache, doc_emb)

    # 서빙과 같게 질문 하나씩 임베딩한 시간
    sample = [q["query"] for q in (queries or drafts)][: args.latency_samples]
    latencies: list[float] = []
    if sample:
        encode_queries(model, c, sample[:3], 1)  # 예열
        for text in sample:
            t0 = time.perf_counter()
            encode_queries(model, c, [text], 1)
            latencies.append((time.perf_counter() - t0) * 1000)
    rss_peak = max(rss_loaded, rss_mb())

    ids = np.array([w["workId"] for w in corpus])
    titles = {w["workId"]: w.get("title") or "" for w in corpus}

    def top_ids(q_emb: np.ndarray) -> list[list[int]]:
        scores = q_emb @ doc_emb.T
        k = min(TOP_K, scores.shape[1])
        part = np.argpartition(-scores, k - 1, axis=1)[:, :k]
        order = np.take_along_axis(part, np.argsort(-np.take_along_axis(scores, part, axis=1), axis=1), axis=1)
        return [ids[row].tolist() for row in order]

    quality: dict = {}
    per_query: list[dict] = []
    if queries:
        ranked = top_ids(encode_queries(model, c, [q["query"] for q in queries], args.batch_size))
        ranks = [first_rank(r, set(q["target_work_ids"])) for q, r in zip(queries, ranked)]
        quality["all"] = summarize(ranks)
        quality["all"]["hit@10_ci95"] = bootstrap_ci(hits(ranks, 10))
        quality["all"]["mrr@10_ci95"] = bootstrap_ci(reciprocal(ranks, 10))
        for style in sorted({q.get("style", "-") for q in queries}):
            quality[style] = summarize([rk for q, rk in zip(queries, ranks) if q.get("style", "-") == style])
        per_query = [{"id": q["id"], "rank": rk, "top5": r[:5]} for q, r, rk in zip(queries, ranked, ranks)]

    draft_top: dict[str, list[str]] = {}
    draft_ids: dict[str, list[int]] = {}
    if drafts:
        ranked = top_ids(encode_queries(model, c, [d["query"] for d in drafts], args.batch_size))
        draft_top = {d["id"]: [titles[i] for i in r[:5]] for d, r in zip(drafts, ranked)}
        draft_ids = {d["id"]: r[:10] for d, r in zip(drafts, ranked)}  # 판정 후보 모으기용

    result = {
        "key": c.key, "name": c.name, "params": c.params, "dims": int(doc_emb.shape[1]), "license": c.license,
        "note": c.note, "load_s": round(load_s, 1), "rss_model_mb": round(rss_loaded - rss_before),
        "rss_peak_mb": round(rss_peak), "disk_mb": model_disk_mb(c.name), "docs_per_s": docs_per_s,
        "query_ms_p50": round(percentile(latencies, 50), 1), "query_ms_p95": round(percentile(latencies, 95), 1),
        "quality": quality, "per_query": per_query, "draft_top5": draft_top, "draft_top10_ids": draft_ids,
    }
    del model, doc_emb
    gc.collect()
    return result


def fmt(v) -> str:
    return "-" if v is None else str(v)


def write_report(out: Path, meta: dict, results: list[dict], drafts: list[dict]) -> None:
    lines = [
        "# 임베딩 모델 비교 (AI-03a)", "",
        f"- 실행: {meta['started']} · {meta['machine']}",
        f"- 작품 {meta['corpus_size']}개 (embed_text {meta['embed_text']}, 최대 {meta['max_seq_len']} 토큰) · "
        f"작품 찾기 질문 {meta['n_queries']}개 · 눈 비교 질문 {meta['n_drafts']}개",
        "- 벡터 검색만 (BM25 · 필터 없음), 코사인 유사도 전수 비교", "",
        "## 품질: 작품 찾기 질문", "",
    ]
    if meta["n_queries"] < MIN_QUERIES:
        lines += [f"> 질문이 {meta['n_queries']}개라 {MIN_QUERIES}개보다 적다. 아래 차이는 믿기 어렵다.", ""]
    lines += [
        "| 모델 | 질문 수 | hit@1 | hit@5 | hit@10 (95% 구간) | hit@20 | MRR@10 (95% 구간) | 정상 hit@10 | 대충 hit@10 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in results:
        q = r["quality"].get("all", {})
        ci_h, ci_m = q.get("hit@10_ci95"), q.get("mrr@10_ci95")
        lines.append(
            f"| {r['key']} | {fmt(q.get('n'))} | {fmt(q.get('hit@1'))} | {fmt(q.get('hit@5'))} | "
            f"{fmt(q.get('hit@10'))} ({ci_h[0] if ci_h else '-'}~{ci_h[1] if ci_h else '-'}) | {fmt(q.get('hit@20'))} | "
            f"{fmt(q.get('mrr@10'))} ({ci_m[0] if ci_m else '-'}~{ci_m[1] if ci_m else '-'}) | "
            f"{fmt(r['quality'].get('정상', {}).get('hit@10'))} | {fmt(r['quality'].get('대충', {}).get('hit@10'))} |"
        )
    scored = [r for r in results if r["per_query"]]
    if len(scored) > 1:
        best = max(scored, key=lambda r: r["quality"]["all"]["mrr@10"])
        rr = {r["key"]: reciprocal([x["rank"] for x in r["per_query"]], 10) for r in scored}
        lines += ["", f"MRR@10 1위 `{best['key']}` 와 같은 질문으로 비교 (질문을 다시 뽑았을 때 1위가 더 높게 나온 비율. "
                  "0.95 이상이면 차이가 우연이 아니라고 볼 수 있다)", "",
                  "| 비교 대상 | 1위가 더 높은 비율 |", "| --- | --- |"]
        for r in scored:
            if r is not best:
                lines.append(f"| {r['key']} | {paired_win_rate(rr[best['key']], rr[r['key']])} |")
    lines += [
        "", "## 비용", "",
        "| 모델 | 파라미터 | 차원 | 모델 파일 MB | 불러온 뒤 메모리 MB | 최대 메모리 MB | 질문 1개 ms (p50 / p95) | 작품 임베딩 개/초 | 라이선스 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in results:
        lines.append(
            f"| {r['key']} | {r['params']} | {r['dims']} | {fmt(r['disk_mb'])} | {r['rss_model_mb']} | "
            f"{r['rss_peak_mb']} | {r['query_ms_p50']} / {r['query_ms_p95']} | {fmt(r['docs_per_s'])} | {r['license']} |"
        )
    lines += [
        "", "- 메모리는 이 노트북 프로세스 RSS 라 서버와 다르다. fp32 그대로 잰 값이고 양자화 · ONNX 는 AI-03b",
        "- 작품 임베딩 속도가 `-` 면 저장해 둔 벡터를 썼다는 뜻", "",
    ]
    if drafts:
        lines += ["## 눈 비교: 초안 질문 상위 5개", "", "draft_top5.csv 를 엑셀로 열어서 본다.", ""]
    (out / "report.md").write_text("\n".join(lines), encoding="utf-8")

    if drafts:
        with (out / "draft_top5.csv").open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["ID", "질문"] + [r["key"] for r in results])
            for d in drafts:
                w.writerow([d["id"], d["query"]] + [" / ".join(r["draft_top5"].get(d["id"], [])) for r in results])


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--works", type=Path, required=True)
    p.add_argument("--queries", type=Path, help="작품 찾기 질문 jsonl (make_queries 결과)")
    p.add_argument("--draft", type=Path, help="눈 비교용 질문 jsonl ({id, query})")
    p.add_argument("--models", default=",".join(c.key for c in CANDIDATES),
                   help=f"쉼표로 구분. 고를 수 있는 값: {', '.join(BY_KEY)}")
    p.add_argument("--corpus-size", type=int, default=None, help="작품 수를 줄여서 빨리 볼 때. 정답 작품은 항상 포함")
    p.add_argument("--embed-text", choices=list(EMBED_TEXTS), default="v0",
                   help="작품 글 조합 (AI-04b 후보). v0 = 장르 · 유형 · 해시태그 · 설명")
    p.add_argument("--max-seq-len", type=int, default=512)
    p.add_argument("--batch-size", type=int, default=16)
    p.add_argument("--latency-samples", type=int, default=50)
    p.add_argument("--threads", type=int, default=None, help="torch CPU 스레드 수. 서버 코어 수에 맞춰 보기")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--cache-dir", type=Path, default=Path("data/embeddings"))
    p.add_argument("--out-dir", type=Path, default=Path("eval/results/embedding"))
    args = p.parse_args(argv)

    if args.threads:
        torch.set_num_threads(args.threads)
    unknown = [k for k in args.models.split(",") if k not in BY_KEY]
    if unknown:
        p.error(f"모르는 모델: {unknown}")
    queries, drafts = read_jsonl(args.queries), read_jsonl(args.draft)
    if not queries and not drafts:
        p.error("--queries 나 --draft 중 하나는 있어야 한다")

    targets = {i for q in queries for i in q["target_work_ids"]}
    corpus = build_corpus(load_works(args.works), targets, args.corpus_size, args.seed)
    missing = targets - {w["workId"] for w in corpus}
    if missing:
        print(f"경고: 작품 목록에 없는 정답 작품 {len(missing)}개. 해당 질문은 뺀다", file=sys.stderr)
        queries = [q for q in queries if not set(q["target_work_ids"]) & missing]
    texts = [EMBED_TEXTS[args.embed_text](w) for w in corpus]
    chash = corpus_hash(texts)

    started = datetime.now()
    out = args.out_dir / f"{started.strftime('%Y%m%d-%H%M%S')}-{args.embed_text}"
    out.mkdir(parents=True, exist_ok=True)
    meta = {
        "started": started.isoformat(timespec="seconds"),
        "machine": f"{platform.processor() or platform.machine()} · RAM {psutil.virtual_memory().total / 2**30:.1f}GB · "
                   f"torch 스레드 {torch.get_num_threads()}",
        "corpus_size": len(corpus), "corpus_hash": chash, "embed_text": args.embed_text,
        "max_seq_len": args.max_seq_len,
        "n_queries": len(queries), "n_drafts": len(drafts), "hf_home": os.environ.get("HF_HOME"),
    }
    results = []
    for key in args.models.split(","):
        results.append(run_candidate(BY_KEY[key], corpus, texts, chash, queries, drafts, args))
        (out / "results.json").write_text(json.dumps({"meta": meta, "results": results}, ensure_ascii=False, indent=1),
                                          encoding="utf-8")
        write_report(out, meta, results, drafts)
    print(f"\n결과: {out / 'report.md'}", file=sys.stderr)


if __name__ == "__main__":
    main()
