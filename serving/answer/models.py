"""답변 도메인의 내부 데이터 타입. 답변기가 스트리밍하며 넘기는 조각."""

from dataclasses import dataclass, field

from schemas.events import Usage
from schemas.tools import RecommendPick


@dataclass(frozen=True)
class TextDelta:
    """답변 글 한 조각. 받는 대로 token 이벤트로 내보낸다."""

    text: str


@dataclass(frozen=True)
class AnswerDone:
    """스트림 끝. 고른 작품 · 거절 여부 · 모델 사용량."""

    picks: list[RecommendPick]
    refused: bool
    usage: list[Usage] = field(default_factory=list)
