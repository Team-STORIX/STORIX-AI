"""① 조건 추출 출력 형식 · 검증. 질문 · 최근 대화를 Haiku 가 읽고 아래 칸을 채운다.

표현("아까", "말고", "두 번째 거")을 코드로 찾지 않는다. 해석은 모델이 하고, 코드는 칸 모양과 값 검증만 한다.
enum 칸(유형 · 장르 · 플랫폼)의 값 목록은 기동 때 받은 catalog 에서 만든다 (하드코딩 금지).
"""

from serving.search.models import Adult, Conditions, Purpose
from serving.search.ports import Catalog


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
        "inappropriate": {"type": "boolean",
                          "description": "누군가를 향한 욕설 · 비하 · 혐오, 작품과 무관한 성적 · 폭력 묘사 요구면 true. 작품의 소재 · 장르는 false"},
        "work_types": _enum_list(catalog.names("works_type"), "사용자가 유형 이름(웹툰 · 웹소설 · 단행본)을 말한 작품 유형. '만화' · '소설' · '책' 은 여기 넣지 말고 vague_work_types 에. 말 안 했으면 빈 배열"),
        "vague_work_types": _enum_list(catalog.names("works_type"),
                                       "'만화' · '소설' · '책' 이 가리킬 수 있는 유형 전부 (만화 → 웹툰과 만화 둘 다, 소설 → 웹소설과 단행본 둘 다, 책 → 전부). 없으면 빈 배열"),
        "genres": _enum_list(catalog.names("genre"), "사용자가 말한 장르. 말 안 했으면 빈 배열"),
        "platforms": _enum_list(catalog.names("platform"), "사용자가 말한 연재 플랫폼. 말 안 했으면 빈 배열"),
        "adult": {"type": "string", "enum": [a.value for a in Adult],
                  "description": "19금을 원하면 INCLUDE, 빼 달라면 EXCLUDE, 말 안 했으면 UNSPECIFIED"},
        "purpose": {"type": "string", "enum": [p.value for p in Purpose],
                    "description": "이미 본 특정 작품을 찾으면 FIND, 새로 읽을 작품을 찾으면 RECOMMEND. 애매하면 FIND"},
        "keywords": _text_list("찾는 소재 · 분위기 · 장면을 짧은 말로. 예: 육아, 은발, 회귀, 밝은"),
        "exclude_keywords": _text_list("빼 달라고 한 소재 · 분위기. 예: '피폐한 거 말고' → 피폐"),
        "reference_work_ids": _id_list("이전에 보여 준 작품 중 '이것과 비슷하게'라고 가리킨 작품 ID"),
        "exclude_work_ids": _id_list("이전에 보여 준 작품 중 별로였다 · 봤다 · 빼 달라고 한 작품 ID"),
        "refers_to_favorites": {"type": "boolean",
                                "description": "'내 관심 작품이랑 비슷한' 처럼 사용자의 관심 작품을 기준으로 찾으면 true"},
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


def _squash(text: str) -> str:
    return "".join(text.split())


def split_work_types(work_types: tuple[str, ...], vague: tuple[str, ...], catalog: Catalog,
                     user_text: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """모델이 분명한 유형으로 뽑았어도 사용자가 그 유형 이름을 쓰지 않았거나 챗봇 설정에서 고를 수 없는 유형이면
    모호한 표현으로 옮긴다. "소설" → 웹소설, "책" → 단행본, "만화" → 만화(출판) 처럼 모델이 가까운 이름 하나로 정해 버려서다.
    이름은 앞 두 글자만 본다. 줄임말("웹소")은 분명한 유형이고, "소설" · "책" 에는 그 두 글자(웹소 · 단행)가 없다."""
    text = _squash(user_text)
    selectable = set(catalog.selectable_works_types)
    explicit = tuple(t for t in work_types
                     if t in selectable and _squash(catalog.label("works_type", t))[:2] in text)
    moved = tuple(t for t in work_types if t not in explicit)
    return explicit, tuple(dict.fromkeys(vague + moved)) if not explicit else ()


def parse_conditions(data: dict, catalog: Catalog, shown_work_ids: set[int], user_text: str | None = None) -> Conditions:
    """모델 출력을 검증해 Conditions 로. enum 밖 값 · 보여 준 적 없는 작품 ID 는 버린다 (지어낸 값 차단).
    user_text(질문 + 최근 사용자 턴)를 주면 작품 유형이 정말 분명히 말한 것인지 확인한다 (split_work_types)."""
    try:
        adult = Adult(data.get("adult", Adult.UNSPECIFIED))
    except ValueError:
        adult = Adult.UNSPECIFIED
    try:
        purpose = Purpose(data.get("purpose", Purpose.FIND))
    except ValueError:
        purpose = Purpose.FIND
    keywords = _texts(data.get("keywords"))
    # 같은 말이 찾는 말 · 빼는 말 둘 다에 있으면 모델이 헷갈린 것. 빼는 쪽을 버린다 (태그 must_not 은 후보를 크게 줄여서)
    exclude_keywords = tuple(k for k in _texts(data.get("exclude_keywords")) if k not in keywords)
    work_types = _known(data.get("work_types"), set(catalog.names("works_type")))
    vague_work_types = _known(data.get("vague_work_types"), set(catalog.names("works_type")))
    if user_text is not None:
        work_types, vague_work_types = split_work_types(work_types, vague_work_types, catalog, user_text)
    return Conditions(
        off_topic=data.get("off_topic") is True,
        inappropriate=data.get("inappropriate") is True,
        work_types=work_types,
        vague_work_types=vague_work_types,
        genres=_known(data.get("genres"), set(catalog.names("genre"))),
        platforms=_known(data.get("platforms"), set(catalog.names("platform"))),
        adult=adult,
        purpose=purpose,
        keywords=keywords,
        exclude_keywords=exclude_keywords,
        reference_work_ids=_ids(data.get("reference_work_ids"), shown_work_ids),
        exclude_work_ids=_ids(data.get("exclude_work_ids"), shown_work_ids),
        refers_to_shown=data.get("refers_to_shown") is True and bool(shown_work_ids),
        refers_to_favorites=data.get("refers_to_favorites") is True,
        target_titles=_texts(data.get("target_titles")),
        reference_titles=_texts(data.get("reference_titles")),
    )
