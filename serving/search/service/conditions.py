"""① 조건 추출 결과. 질문 · 최근 대화를 Haiku 가 읽고 아래 칸을 채운다.

표현("아까", "말고", "두 번째 거")을 코드로 찾지 않는다. 해석은 모델이 하고, 코드는 칸 모양과 값 검증만 한다.
enum 칸(유형 · 장르 · 플랫폼)의 값 목록은 기동 때 받은 catalog 에서 만든다 (하드코딩 금지).
"""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol

from schemas.events import Usage


class Catalog(Protocol):
    """serving.core.catalog.Catalog 중 파이프라인이 쓰는 부분. 파이프라인이 BE 클라이언트(httpx)를 import 하지 않게"""

    def names(self, kind: str) -> list[str]: ...

    def label(self, kind: str, name: str) -> str: ...


class Adult(StrEnum):
    INCLUDE = "INCLUDE"  # 19금도 보여 달라고 함
    EXCLUDE = "EXCLUDE"  # 19금 빼 달라고 함
    UNSPECIFIED = "UNSPECIFIED"  # 말 안 함 → Spring 이 넘긴 챗봇 설정


@dataclass(frozen=True)
class Conditions:
    off_topic: bool = False
    work_types: tuple[str, ...] = ()
    genres: tuple[str, ...] = ()
    platforms: tuple[str, ...] = ()
    adult: Adult = Adult.UNSPECIFIED
    # 소재 · 분위기. 거르지 않고 검색 점수만 올린다
    keywords: tuple[str, ...] = ()
    # 사용자가 빼 달라고 한 소재 · 분위기. 검색어에 넣지 않는다 (BM25 · 임베딩은 부정을 못 다룸)
    exclude_keywords: tuple[str, ...] = ()
    # 이전 대화에서 보여 준 작품 중 "이것과 비슷하게" · "이건 빼고"
    reference_work_ids: tuple[int, ...] = ()
    exclude_work_ids: tuple[int, ...] = ()
    # 이전에 보여 준 작품을 가리키는데 어느 것인지 말로만 묘사함 ("그 육아물"). 검색이 보여 준 작품 안에서 keywords 로 먼저 찾는다
    refers_to_shown: bool = False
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


def _enum_list(names: list[str], description: str) -> dict:
    return {"type": "array", "items": {"type": "string", "enum": names}, "description": description}


def _text_list(description: str) -> dict:
    return {"type": "array", "items": {"type": "string"}, "description": description}


def _id_list(description: str) -> dict:
    return {"type": "array", "items": {"type": "integer"}, "description": description}


def output_schema(catalog: Catalog) -> dict:
    """structured outputs 에 넘길 JSON Schema. catalog 가 같으면 바이트가 같아 캐시가 깨지지 않는다."""
    properties = {
        "off_topic": {"type": "boolean", "description": "작품 찾기 · 추천과 상관없는 질문이면 true"},
        "work_types": _enum_list(catalog.names("works_type"), "사용자가 말한 작품 유형. 말 안 했으면 빈 배열"),
        "genres": _enum_list(catalog.names("genre"), "사용자가 말한 장르. 말 안 했으면 빈 배열"),
        "platforms": _enum_list(catalog.names("platform"), "사용자가 말한 연재 플랫폼. 말 안 했으면 빈 배열"),
        "adult": {"type": "string", "enum": [a.value for a in Adult],
                  "description": "19금을 원하면 INCLUDE, 빼 달라면 EXCLUDE, 말 안 했으면 UNSPECIFIED"},
        "keywords": _text_list("찾는 소재 · 분위기 · 장면을 짧은 말로. 예: 육아, 은발, 회귀, 밝은"),
        "exclude_keywords": _text_list("빼 달라고 한 소재 · 분위기. 예: '피폐한 거 말고' → 피폐"),
        "reference_work_ids": _id_list("이전에 보여 준 작품 중 '이것과 비슷하게'라고 가리킨 작품 ID"),
        "exclude_work_ids": _id_list("이전에 보여 준 작품 중 별로였다 · 봤다 · 빼 달라고 한 작품 ID"),
        "refers_to_shown": {"type": "boolean",
                            "description": "이전에 보여 준 작품을 가리키는데 어느 작품인지 ID 로 확신할 수 없을 때 true"},
        "target_titles": _text_list("사용자가 제목을 말하고 그 작품 자체를 찾는 경우의 제목"),
        "reference_titles": _text_list("'○○ 같은 작품'처럼 기준으로 말한 제목"),
    }
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def _known(values, allowed: set[str]) -> tuple[str, ...]:
    out: list[str] = []
    for value in values or []:
        if value in allowed and value not in out:
            out.append(value)
    return tuple(out)


def _texts(values) -> tuple[str, ...]:
    out: list[str] = []
    for value in values or []:
        text = str(value).strip()
        if text and text not in out:
            out.append(text)
    return tuple(out)


def _ids(values, allowed: set[int]) -> tuple[int, ...]:
    out: list[int] = []
    for value in values or []:
        if isinstance(value, int) and value in allowed and value not in out:
            out.append(value)
    return tuple(out)


def parse_conditions(data: dict, catalog: Catalog, shown_work_ids: set[int]) -> Conditions:
    """모델 출력을 검증해 Conditions 로. enum 밖 값 · 보여 준 적 없는 작품 ID 는 버린다 (지어낸 값 차단)."""
    try:
        adult = Adult(data.get("adult", Adult.UNSPECIFIED))
    except ValueError:
        adult = Adult.UNSPECIFIED
    keywords = _texts(data.get("keywords"))
    # 같은 말이 찾는 말 · 빼는 말 둘 다에 있으면 모델이 헷갈린 것. 빼는 쪽을 버린다 (태그 must_not 은 후보를 크게 줄여서)
    exclude_keywords = tuple(k for k in _texts(data.get("exclude_keywords")) if k not in keywords)
    return Conditions(
        off_topic=data.get("off_topic") is True,
        work_types=_known(data.get("work_types"), set(catalog.names("works_type"))),
        genres=_known(data.get("genres"), set(catalog.names("genre"))),
        platforms=_known(data.get("platforms"), set(catalog.names("platform"))),
        adult=adult,
        keywords=keywords,
        exclude_keywords=exclude_keywords,
        reference_work_ids=_ids(data.get("reference_work_ids"), shown_work_ids),
        exclude_work_ids=_ids(data.get("exclude_work_ids"), shown_work_ids),
        refers_to_shown=data.get("refers_to_shown") is True and bool(shown_work_ids),
        target_titles=_texts(data.get("target_titles")),
        reference_titles=_texts(data.get("reference_titles")),
    )


@dataclass(frozen=True)
class ExtractResult:
    conditions: Conditions = field(default_factory=Conditions)
    usage: tuple[Usage, ...] = ()
