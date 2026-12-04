"""전체 색인: 덤프 한 줄 → IndexWork 변환, 건너뛰기, ES 에 실제로 넣고 별칭 옮기기 (ES 있을 때만)."""

import json
import os
import uuid

import pytest

from indexing.es_index import ALIAS
from indexing.full_index import SkipWork, build, read_dump, split_names, to_index_work
from serving.core.catalog import load_catalog_file
from tests.conftest import CATALOG_FILE

CATALOG = load_catalog_file(CATALOG_FILE)
# 덤프와 같은 모양의 가짜 작품. 실제 작품 데이터는 쓰지 않는다
ADULT_LABEL = CATALOG.label("age_classification", CATALOG.raw.adult_age_classifications[0])
ALL_LABEL = next(CATALOG.label("age_classification", n) for n in CATALOG.names("age_classification")
                 if not CATALOG.is_adult(n))
TYPE = CATALOG.names("works_type")[0]
GENRE = CATALOG.names("genre")[0]
PLATFORM = CATALOG.names("platform")[0]


def row(**overrides) -> dict:
    base = {"workId": 1, "title": " 은발 꼬마 키우기 ", "description": "은발 꼬마를 키우는 육아물",
            "genre": CATALOG.label("genre", GENRE), "worksType": CATALOG.label("works_type", TYPE),
            "ageClassification": ALL_LABEL, "platforms": [PLATFORM], "hashtags": ["육아물", "육아물", "힐링"],
            "nicknames": ["은꼬"], "originalAuthor": "가, 나", "author": "나", "artistName": "다",
            "illustrator": "표지 작가", "avgRating": 4.5, "reviewsCount": 3}
    return base | overrides


def test_row_becomes_index_work_with_enum_names():
    work = to_index_work(row(), CATALOG)
    assert work.work_type == TYPE and work.genres == [GENRE] and work.platforms == [PLATFORM]
    assert work.title == "은발 꼬마 키우기"
    assert work.tags == ["육아물", "힐링"]
    assert work.authors == ["가", "나", "다"]  # 표지 일러스트는 빠짐
    assert work.adult is False


def test_adult_comes_from_catalog():
    assert to_index_work(row(ageClassification=ADULT_LABEL), CATALOG).adult is True


@pytest.mark.parametrize("field", ["worksType", "genre", "ageClassification"])
def test_unknown_enum_is_skipped(field):
    with pytest.raises(SkipWork):
        to_index_work(row(**{field: "없는 값"}), CATALOG)


def test_unknown_platform_is_skipped():
    with pytest.raises(SkipWork):
        to_index_work(row(platforms=["NOT_A_PLATFORM"]), CATALOG)


def test_empty_optional_fields():
    work = to_index_work(row(genre=None, hashtags=None, nicknames=None, author=None, artistName=None,
                             originalAuthor=None, description=None), CATALOG)
    assert work.genres == [] and work.tags == [] and work.authors == [] and work.description == ""


def test_split_names():
    assert split_names("가, 나", None, "", "나 ,다") == ["가", "나", "다"]


def test_read_dump(tmp_path):
    path = tmp_path / "works.jsonl"
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in [row(), row(workId=2)]) + "\n\n", encoding="utf-8")
    assert [r["workId"] for r in read_dump(path)] == [1, 2]


ES_URL = os.environ.get("STORIX_AI_TEST_ES_URL")


@pytest.fixture
def es():
    if not ES_URL:
        pytest.skip("STORIX_AI_TEST_ES_URL 없음")
    from elasticsearch import Elasticsearch

    client = Elasticsearch(ES_URL)
    if client.indices.exists_alias(name=ALIAS):
        pytest.skip("이 ES 에 이미 works_ai 별칭이 있어 건드리지 않는다")
    created: list[str] = []
    yield client, created
    for name in created:
        client.indices.delete(index=name, ignore_unavailable=True)


def test_build_indexes_and_moves_alias(es):
    client, created = es
    rows = [row(workId=1), row(workId=2, worksType="없는 값"), row(workId=3, ageClassification=ADULT_LABEL)]
    report = build(client, rows, CATALOG, f"test_{uuid.uuid4().hex[:8]}")
    created.append(report.index)

    assert (report.read, report.indexed, len(report.skipped_ids)) == (3, 2, 1)
    assert report.alias_moved
    assert client.count(index=ALIAS)["count"] == 2
    second = build(client, [row(workId=9)], CATALOG, f"test_{uuid.uuid4().hex[:8]}")
    created.append(second.index)
    assert list(client.indices.get_alias(name=ALIAS)) == [second.index]


def test_build_without_alias(es):
    client, created = es
    report = build(client, [row()], CATALOG, f"test_{uuid.uuid4().hex[:8]}", move_alias=False)
    created.append(report.index)
    assert not report.alias_moved and not client.indices.exists_alias(name=ALIAS)
