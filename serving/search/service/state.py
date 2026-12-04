"""파이프라인 단계 사이에 넘기는 값. 단계 함수는 state 를 받아 자기 칸을 채워 돌려준다."""

from dataclasses import dataclass, field

from schemas.events import Usage
from schemas.search import SearchStreamRequest
from serving.search.service.conditions import Conditions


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
    # 연재 플랫폼 · 작가 (사람이 읽는 이름). 카드의 플랫폼은 Spring 이 DB 값으로 채우고, 이건 답변 근거용
    platforms: tuple[str, ...] = field(default_factory=tuple)
    authors: tuple[str, ...] = field(default_factory=tuple)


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
    # 답변 모델에 넘기는 이번 검색 조건 요약 (사람이 읽는 말). 검색이 채운다
    search_summary: str = ""
    # 모델 호출마다 하나. done 이벤트에 그대로 싣는다
    usage: list[Usage] = field(default_factory=list)
