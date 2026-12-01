"""정답 작품이 몇 번째에 나왔는지로 매기는 점수. 외부 라이브러리 없이 돈다."""

from statistics import mean


def first_rank(ranked: list[int], targets: set[int]) -> int | None:
    """정답 작품 중 가장 먼저 나온 순위 (1부터). 없으면 None."""
    for i, work_id in enumerate(ranked, 1):
        if work_id in targets:
            return i
    return None


def summarize(ranks: list[int | None], ks: tuple[int, ...] = (1, 5, 10, 20), mrr_at: int = 10) -> dict:
    if not ranks:
        return {"n": 0}
    out: dict = {"n": len(ranks)}
    for k in ks:
        out[f"hit@{k}"] = round(mean(1.0 if r is not None and r <= k else 0.0 for r in ranks), 4)
    out[f"mrr@{mrr_at}"] = round(mean(1.0 / r if r is not None and r <= mrr_at else 0.0 for r in ranks), 4)
    return out


MIN_QUERIES = 30  # 이보다 적으면 모델 사이 차이를 믿기 어렵다


def bootstrap_ci(values: list[float], n_boot: int = 2000, seed: int = 0, level: float = 0.95) -> tuple[float, float]:
    """질문을 다시 뽑아 평균을 여러 번 구한 95% 구간. 질문 수가 적을수록 넓어진다."""
    import random

    if not values:
        return (0.0, 0.0)
    rng = random.Random(seed)
    n = len(values)
    means = sorted(sum(values[rng.randrange(n)] for _ in range(n)) / n for _ in range(n_boot))
    lo = means[int((1 - level) / 2 * n_boot)]
    hi = means[min(n_boot - 1, int((1 + level) / 2 * n_boot))]
    return (round(lo, 4), round(hi, 4))


def paired_win_rate(a: list[float], b: list[float], n_boot: int = 2000, seed: int = 0) -> float:
    """같은 질문으로 비교한 두 모델. 질문을 다시 뽑았을 때 a 의 평균이 b 보다 높게 나온 비율."""
    import random

    if not a or len(a) != len(b):
        return 0.0
    rng = random.Random(seed)
    n = len(a)
    wins = 0
    for _ in range(n_boot):
        idx = [rng.randrange(n) for _ in range(n)]
        wins += sum(a[i] - b[i] for i in idx) > 0
    return round(wins / n_boot, 3)


def hits(ranks: list[int | None], k: int) -> list[float]:
    return [1.0 if r is not None and r <= k else 0.0 for r in ranks]


def reciprocal(ranks: list[int | None], k: int = 10) -> list[float]:
    return [1.0 / r if r is not None and r <= k else 0.0 for r in ranks]


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    i = min(len(s) - 1, max(0, round(p / 100 * (len(s) - 1))))
    return s[i]
