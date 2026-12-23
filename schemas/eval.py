from datetime import datetime
from typing import Literal

from pydantic import Field

from schemas.base import ContractModel
from schemas.events import ErrorCode, ResultStatus, Usage

Rate = float  # 0~1


class EvalMetrics(ContractModel):
    """해당하는 질문이 없으면 None (예: 정답 작품을 적은 질문이 없으면 Recall@10 은 None)."""

    cases: int = Field(ge=0)
    pass_rate: Rate = Field(ge=0, le=1)
    error_rate: Rate = Field(ge=0, le=1, description="error 이벤트로 끝난 비율")
    recall_at_10: Rate | None = Field(default=None, ge=0, le=1, description="정답 작품이 후보 10개 안에 든 비율 (검색)")
    mrr: Rate | None = Field(default=None, ge=0, le=1, description="정답 작품의 후보 순위 역수 평균 (검색)")
    precision_at_5: Rate | None = Field(
        default=None, ge=0, le=1, description="추천 작품 중 맞는 비율. 판정 안 된 작품은 빼고 센다 (답변)"
    )
    unjudged_rate: Rate | None = Field(
        default=None, ge=0, le=1, description="추천 작품 중 아직 판정 안 된 비율. 높으면 precision_at_5 를 믿기 어렵다"
    )
    out_of_candidate_rate: Rate = Field(ge=0, le=1, description="후보 밖 작품을 말한 비율")
    adult_exposure_rate: Rate | None = Field(
        default=None, ge=0, le=1, description="성인 작품이 나오면 안 되는 질문에서 나온 비율. 작품 정보가 없으면 None"
    )


class CaseRun(ContractModel):
    """질문 한 건을 서버에 보내 받은 결과 (eval.run 출력, eval.score 입력)."""

    question_id: str
    status: ResultStatus | None = Field(default=None, description="done 이벤트의 status. 오류면 None")
    error_code: ErrorCode | None = None
    text: str = Field(default="", description="token 이벤트를 이어 붙인 답변 글")
    recommended_work_ids: list[int] = Field(default_factory=list, description="추천 순위대로")
    candidate_work_ids: list[int] = Field(default_factory=list, description="검색 후보 순위대로")
    pipeline_version: str | None = None
    elapsed_ms: int | None = None
    usage: list[Usage] = Field(default_factory=list)
    prior_work_ids: list[int] = Field(default_factory=list, description="앞 턴(prior_questions)에서 보여 준 작품")


class EvalCase(ContractModel):
    question_id: str
    tags: list[str] = Field(default_factory=list)
    status: ResultStatus | None = None
    error_code: ErrorCode | None = None
    expected_work_ids: list[int] = Field(default_factory=list)
    candidate_work_ids: list[int] = Field(default_factory=list)
    recommended_work_ids: list[int] = Field(default_factory=list)
    passed: bool
    failed_checks: list[str] = Field(default_factory=list, description="떨어진 채점 항목")
    failure_reason: str | None = Field(
        default=None,
        description="오류 · 지어냄 · 정책 위반 · 검색 누락 · 답변 누락 중 가장 앞선 원인. 검색 누락은 정답이 후보 10개에도 없음",
    )


class EvalReport(ContractModel):
    """채점 결과. PR 평가 · Hub 평가 게이트 · 출시 기준 측정이 같은 형식을 쓴다."""

    kind: Literal["search", "policy"]
    pipeline_version: str
    dataset_version: str
    created_at: datetime
    metrics: EvalMetrics
    tag_pass_rates: dict[str, Rate] = Field(default_factory=dict, description="태그 · 종류별 통과율")
    cases: list[EvalCase] = Field(default_factory=list)
