"""⑦ 답변 결과 정리. 답변기가 고른 작품 중 후보 밖 · 중복을 거르고 순위를 다시 매긴다."""

from schemas.common import ClueSource
from schemas.events import MatchedClue, RecommendedWork
from schemas.tools import RecommendPick
from serving.search.models import Candidate

MAX_WORKS = 5


def _same_title(title: str) -> str:
    return "".join(ch for ch in title.lower() if ch.isalnum())


def to_recommended(picks: list[RecommendPick], candidates: list[Candidate]) -> list[RecommendedWork]:
    """후보 밖 작품 · 중복은 버리고 순서대로 최대 5개. 순위는 남은 순서로 다시 매긴다.
    제목이 같은 작품(웹툰판 · 웹소설판)은 먼저 나온 하나만 남긴다."""
    titles = {c.work_id: _same_title(c.title) for c in candidates}
    seen: set[int] = set()
    seen_titles: set[str] = set()
    works: list[RecommendedWork] = []
    for pick in picks:
        if pick.work_id not in titles or pick.work_id in seen or titles[pick.work_id] in seen_titles:
            continue
        seen.add(pick.work_id)
        seen_titles.add(titles[pick.work_id])
        works.append(RecommendedWork(
            rank=len(works) + 1,
            work_id=pick.work_id,
            reason=pick.reason,
            matched_clues=[MatchedClue(text=c.text, source=ClueSource(c.source)) for c in pick.matched_clues],
        ))
        if len(works) == MAX_WORKS:
            break
    return works
