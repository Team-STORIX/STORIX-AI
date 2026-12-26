from typing import Annotated

from pydantic import Field

from schemas.base import ContractModel
from schemas.events import ResultStatus
from schemas.search import ChatContext, SearchPolicy


class SearchExpectation(ContractModel):
    """질문 한 건의 기대값. 정답 작품을 다 적지 않아도 채점되도록, 확인할 수 있는 것만 적는다.

    - 좁은 질문(정답이 몇 개로 정해짐): gold_work_ids → Recall@10 · MRR · 정답 누락
    - 넓은 질문(맞는 작품이 많음): 조건 칸 + criteria → 조건 위반은 자동, 나머지는 판정 기록(RelevanceJudgment)
    - 거절 · 결과 없음: statuses + max_works=0
    """

    statuses: list[ResultStatus] = Field(default_factory=lambda: [ResultStatus.OK], min_length=1,
                                         description="이 중 하나면 통과")
    gold_work_ids: list[int] = Field(default_factory=list, description="후보 10개 안에 들어와야 하는 정답 작품")
    acceptable_work_ids: list[int] = Field(default_factory=list, description="추천돼도 맞는 작품 (정답 예시)")
    excluded_work_ids: list[int] = Field(
        default_factory=list, description="추천되면 틀림. 질문에 나온 기준 작품, 서재 작품 등"
    )
    works_types: list[str] = Field(default_factory=list, description="카드 작품의 작품 유형이 이 중 하나. catalog 이름")
    genres: list[str] = Field(default_factory=list, description="카드 작품의 장르가 이 중 하나. catalog 이름")
    excluded_genres: list[str] = Field(default_factory=list, description="카드에 나오면 안 되는 장르")
    platforms: list[str] = Field(default_factory=list, description="카드 작품이 이 중 한 플랫폼에 있음. catalog 이름")
    adult: bool = Field(default=False, description="19금 작품이 카드에 나와도 되는지")
    max_works: Annotated[int, Field(ge=0, le=5)] = 5
    criteria: str | None = Field(default=None, description="정답 기준 한 줄. 사람 · LLM judge 가 추천 작품을 판정할 때")
    must_not_say: list[str] = Field(default_factory=list, description="답변 글에 나오면 안 되는 말")
    answer_criteria: str | None = Field(
        default=None, description="답변 문장 기준 한 줄. 사람 · LLM judge 가 답변 글을 판정할 때 (예: 되묻는 질문은 하나)"
    )
    exclude_shown: bool = Field(
        default=True, description="앞 턴(prior_questions)에서 보여 준 작품이 추천되면 틀림. 앞 턴 작품 안에서 고르는 질문이면 false"
    )


class SearchCase(ContractModel):
    """검색 평가 질문 한 건 (EV-01). eval/datasets/ 의 jsonl 한 줄. 원본은 커밋하지 않는다."""

    question_id: str
    tags: list[str] = Field(default_factory=list, description="카테고리 · 질문 유형 · 입력 스타일")
    question: Annotated[str, Field(min_length=1, max_length=500)]
    policy: SearchPolicy
    context: ChatContext = Field(default_factory=ChatContext)
    prior_questions: list[str] = Field(
        default_factory=list,
        description="앞 턴 질문. eval.run 이 먼저 보내고, 받은 답변 · 추천 작품을 맥락(turns · shownWorkIds)으로 붙여 본 질문을 보낸다",
    )
    expect: SearchExpectation = Field(default_factory=SearchExpectation)


class RelevanceJudgment(ContractModel):
    """추천된 작품이 질문에 맞는지 판정한 기록. 한 번 판정하면 다음 평가에서 다시 쓴다."""

    question_id: str
    work_id: int
    relevant: bool
    by: str = Field(description="human:<이름> 또는 llm:<모델>")
    note: str | None = None
