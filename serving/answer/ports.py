"""답변 도메인의 인터페이스(Protocol). 구현은 serving/answer/client/claude_answerer.py."""

from collections.abc import AsyncIterator
from typing import Protocol

from schemas.search import ChatContext, SearchPolicy
from serving.answer.models import AnswerDone, TextDelta
from serving.search.models import Candidate


class Answerer(Protocol):
    def stream(self, question: str, candidates: list[Candidate], context: ChatContext,
               policy: SearchPolicy, summary: str = "") -> AsyncIterator[TextDelta | AnswerDone]: ...
