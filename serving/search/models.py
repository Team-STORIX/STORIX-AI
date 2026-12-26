"""검색 도메인의 내부 데이터 타입. 단계 함수는 SearchState 를 받아 자기 칸을 채워 돌려준다."""

from dataclasses import dataclass, field
from enum import StrEnum

from schemas.events import Usage
from schemas.search import SearchStreamRequest


class Adult(StrEnum):
    INCLUDE = "INCLUDE"  # 19금도 보여 달라고 함
    EXCLUDE = "EXCLUDE"  # 19금 빼 달라고 함
    UNSPECIFIED = "UNSPECIFIED"  # 말 안 함 → Spring 이 넘긴 챗봇 설정


class Purpose(StrEnum):
    FIND = "FIND"  # 이미 본 특정 작품을 찾음 (제목이 기억나지 않음). 서재 작품도 결과에 포함
    RECOMMEND = "RECOMMEND"  # 새로 읽을 작품을 찾음. 서재 작품은 제외


@dataclass(frozen=True)
class Conditions:
    off_topic: bool = False
    # 누군가를 향한 욕설 · 비하 · 혐오, 작품과 무관한 성적 · 폭력 묘사 요구 (운영 정책 1-2). 검색하지 않고 안내
    inappropriate: bool = False
    work_types: tuple[str, ...] = ()
    # "만화" · "소설" · "책" 처럼 모호한 말이 가리킬 수 있는 유형 전부. 챗봇 설정과 겹치는 것만 쓴다 (policy.work_types)
    vague_work_types: tuple[str, ...] = ()
    genres: tuple[str, ...] = ()
    platforms: tuple[str, ...] = ()
    adult: Adult = Adult.UNSPECIFIED
    # 애매하면 작품 찾기 (정답이 서재에 있어도 빠지지 않게). 조건 추출이 실패해도 같다
    purpose: Purpose = Purpose.FIND
    # 소재 · 분위기. 거르지 않고 검색 점수만 올린다
    keywords: tuple[str, ...] = ()
    # 사용자가 빼 달라고 한 소재 · 분위기. 검색어에 넣지 않는다 (BM25 · 임베딩은 부정을 못 다룸)
    exclude_keywords: tuple[str, ...] = ()
    # 이전 대화에서 보여 준 작품 중 "이것과 비슷하게" · "이건 빼고"
    reference_work_ids: tuple[int, ...] = ()
    exclude_work_ids: tuple[int, ...] = ()
    # 이전에 보여 준 작품을 가리키는데 어느 것인지 말로만 묘사함 ("그 육아물"). 검색이 보여 준 작품 안에서 keywords 로 먼저 찾는다
    refers_to_shown: bool = False
    # "내 관심 작품이랑 비슷한" 처럼 관심 작품을 기준으로 삼음. 관심 작품 ID 는 Spring 이 policy 로 넘긴다
    refers_to_favorites: bool = False
    # 질문에 직접 나온 제목. target = 그 작품 자체를 찾음, reference = "○○ 같은"
    target_titles: tuple[str, ...] = ()
    reference_titles: tuple[str, ...] = ()

    @property
    def stated_adult(self) -> bool | None:
        if self.adult is Adult.INCLUDE:
            return True
        if self.adult is Adult.EXCLUDE:
            return False
        return None


@dataclass(frozen=True)
class ExtractResult:
    conditions: Conditions = field(default_factory=Conditions)
    usage: tuple[Usage, ...] = ()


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
    # 단서가 없어 튜토리얼에서 고른 작품을 기준 작품으로 썼을 때 (reference_work_ids 에 그 작품)
    from_preferred: bool = False
    # 관심 작품을 기준 작품으로 썼을 때 (reference_work_ids 에 관심 작품)
    from_favorites: bool = False
    # 답변 모델에 넘기는 이번 검색 조건 요약 (사람이 읽는 말). 검색이 채운다
    search_summary: str = ""
    # 모델 호출마다 하나. done 이벤트에 그대로 싣는다
    usage: list[Usage] = field(default_factory=list)
