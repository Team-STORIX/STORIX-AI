"""⑦ 답변 서비스. 답변기 인터페이스(Answerer) · 스트림 조각 타입 · 추천 결과 정리(to_recommended).

Claude(Sonnet) 스트리밍 구현은 serving/search/client/claude_answerer.py.
"""

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Protocol

from schemas.common import ClueSource
from schemas.events import MatchedClue, RecommendedWork, Usage
from schemas.search import ChatContext, SearchPolicy
from schemas.tools import RecommendPick
from serving.search.service.state import Candidate

MAX_WORKS = 5


@dataclass(frozen=True)
class TextDelta:
    text: str


@dataclass(frozen=True)
class AnswerDone:
    picks: list[RecommendPick]
    refused: bool
    usage: list[Usage] = field(default_factory=list)


class Answerer(Protocol):
    def stream(self, question: str, candidates: list[Candidate], context: ChatContext,
               policy: SearchPolicy, summary: str = "") -> AsyncIterator[TextDelta | AnswerDone]: ...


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
