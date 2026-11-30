"""파이프라인 단계 사이에 넘기는 값. 단계 함수는 state 를 받아 자기 칸을 채워 돌려준다."""

from dataclasses import dataclass, field

from schemas.events import Usage
from schemas.search import SearchStreamRequest
from serving.pipeline.conditions import Conditions


@dataclass(frozen=True)
class Candidate:
    """검색(②③)이 찾은 작품 후보. 답변 프롬프트에 넣는 값만 담는다."""

    work_id: int
    title: str
    works_type: str
    genre: str | None = None
    description: str = ""
    tags: tuple[str, ...] = field(default_factory=tuple)
    adult: bool = False


@dataclass
class SearchState:
    request: SearchStreamRequest
    # ① 조건 추출 결과
    conditions: Conditions = field(default_factory=Conditions)
    # 질문에 나온 제목을 작품 DB 에서 찾은 결과 (target_titles · reference_titles → 작품 ID)
    target_work_ids: tuple[int, ...] = ()
    reference_work_ids: tuple[int, ...] = ()
    # ②③ 검색 결과
    candidates: list[Candidate] = field(default_factory=list)
    # 모델 호출마다 하나. done 이벤트에 그대로 싣는다
    usage: list[Usage] = field(default_factory=list)
