"""임베딩 비교(eval/embedding)의 점수 계산 · 작품 글 만들기. torch 없이 도는 부분만 본다."""

from eval.embedding.metrics import bootstrap_ci, first_rank, hits, paired_win_rate, reciprocal, summarize
from eval.embedding.works import EMBED_TEXTS, build_corpus, corpus_hash, embed_text_v0


def test_first_rank_finds_earliest_target():
    assert first_rank([5, 3, 9], {9, 3}) == 2
    assert first_rank([5, 3, 9], {7}) is None


def test_summarize_hit_and_mrr():
    out = summarize([1, 4, None, 12])
    assert out["n"] == 4
    assert out["hit@1"] == 0.25
    assert out["hit@5"] == 0.5
    assert out["hit@20"] == 0.75
    assert out["mrr@10"] == round((1 + 1 / 4) / 4, 4)  # 12위는 MRR@10 에서 0


def test_bootstrap_ci_brackets_mean_and_narrows_with_more_questions():
    few = [1.0, 0.0] * 10
    many = [1.0, 0.0] * 200
    lo_f, hi_f = bootstrap_ci(few)
    lo_m, hi_m = bootstrap_ci(many)
    assert lo_f <= 0.5 <= hi_f and lo_m <= 0.5 <= hi_m
    assert hi_m - lo_m < hi_f - lo_f


def test_paired_win_rate():
    better = hits([1, 2, 3, None] * 20, 5)
    worse = hits([1, None, None, None] * 20, 5)
    assert paired_win_rate(better, worse) > 0.95
    assert paired_win_rate(worse, better) < 0.05
    assert reciprocal([2, None]) == [0.5, 0.0]


def test_embed_text_v0_skips_title_and_empty_parts():
    work = {"workId": 1, "title": "제목", "genre": "G", "worksType": "T", "hashtags": ["a", "b"], "description": " 설명 "}
    text = embed_text_v0(work)
    assert "제목" not in text
    assert text == "G · T\n#a #b\n설명"
    assert embed_text_v0({"workId": 2, "description": "설명만"}) == "설명만"


def test_embed_text_variants():
    work = {"workId": 1, "title": " 제목 ", "genre": "G", "worksType": "T", "hashtags": ["a"], "description": "설명"}
    assert EMBED_TEXTS["v0"](work) == "G · T\n#a\n설명"
    assert EMBED_TEXTS["desc"](work) == "설명"
    assert EMBED_TEXTS["tags_desc"](work) == "#a\n설명"
    assert EMBED_TEXTS["title_v0"](work) == "제목\nG · T\n#a\n설명"


def test_build_corpus_keeps_targets_and_skips_empty_description():
    works = [{"workId": i, "description": "d" if i != 3 else ""} for i in range(1, 11)]
    corpus = build_corpus(works, must_include={7, 9}, size=4, seed=0)
    ids = [w["workId"] for w in corpus]
    assert len(ids) == 4 and {7, 9} <= set(ids) and 3 not in ids
    assert ids == sorted(ids)
    assert corpus_hash(["a", "b"]) != corpus_hash(["ab"])
