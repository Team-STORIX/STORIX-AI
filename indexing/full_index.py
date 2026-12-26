"""전체 색인 (AI-04c 1차, 벡터 없이). 작품 덤프(works.jsonl) → works_ai_<버전> → 별칭 works_ai 교체.

    uv run python -m indexing.full_index --dump ~/storix-data/works/prod/<팩>/works.jsonl --es http://localhost:9200

- 덤프는 works-fetch 스킬로 받는다 (레포 밖 ~/storix-data). 이 레포로 복사하지 않는다
- 덤프의 genre · worksType · ageClassification 은 한글 저장값이라 catalog.resolve 로 enum 이름으로 바꾼다
- 새 인덱스를 다 채우고 건수를 확인한 뒤에만 별칭을 옮긴다. 중간에 실패하면 기존 인덱스가 그대로 검색된다
- ES 계정은 STORIX_AI_ES_USER · STORIX_AI_ES_PASSWORD (없으면 인증 없이). 값은 출력하지 않는다
"""

import argparse
import gzip
import json
import logging
import os
import sys
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from elasticsearch import Elasticsearch, helpers
from pydantic import ValidationError

from indexing.es_index import ALIAS, create_index, point_alias
from schemas.index import IndexWork
from serving.core.catalog import Catalog, load_catalog_file

log = logging.getLogger(__name__)

# 작가 칸. 표지 일러스트(illustrator)는 작품을 쓴 사람이 아니라 뺀다
AUTHOR_FIELDS = ("originalAuthor", "author", "artistName")


class SkipWork(ValueError):
    """색인할 수 없는 작품. 이유를 모아 마지막에 보여 준다."""


def split_names(*values: str | None) -> list[str]:
    out: list[str] = []
    for value in values:
        for name in (value or "").split(","):
            name = name.strip()
            if name and name not in out:
                out.append(name)
    return out


def to_index_work(row: dict, catalog: Catalog) -> IndexWork:
    """덤프 한 줄 → 색인 계약 IndexWork. 값이 카탈로그와 안 맞으면 SkipWork."""
    work_type = catalog.resolve("works_type", row.get("worksType"))
    if work_type is None:
        raise SkipWork(f"작품 유형 모름: {row.get('worksType')!r}")
    genre = catalog.resolve("genre", row.get("genre"))
    if row.get("genre") and genre is None:
        raise SkipWork(f"장르 모름: {row.get('genre')!r}")
    if catalog.resolve("age_classification", row.get("ageClassification")) is None:
        raise SkipWork(f"연령가 모름: {row.get('ageClassification')!r}")
    platforms = []
    for value in row.get("platforms") or []:
        name = catalog.resolve("platform", value)
        if name is None:
            raise SkipWork(f"플랫폼 모름: {value!r}")
        if name not in platforms:
            platforms.append(name)
    try:
        return IndexWork(
            work_id=row["workId"],
            title=(row.get("title") or "").strip(),
            nicknames=split_names(*(row.get("nicknames") or [])),
            authors=split_names(*(row.get(f) for f in AUTHOR_FIELDS)),
            description=(row.get("description") or "").strip(),
            tags=split_names(*(row.get("hashtags") or [])),
            genres=[genre] if genre else [],
            work_type=work_type,
            platforms=platforms,
            adult=catalog.is_adult(row.get("ageClassification")),
        )
    except (KeyError, ValidationError) as e:
        raise SkipWork(f"형식 오류: {e.__class__.__name__}") from e


def read_dump(path: Path) -> Iterator[dict]:
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                yield json.loads(line)


@dataclass
class IndexReport:
    index: str
    read: int = 0
    indexed: int = 0
    skipped: Counter = field(default_factory=Counter)
    skipped_ids: list[int] = field(default_factory=list)
    failed_ids: list[int] = field(default_factory=list)
    alias_moved: bool = False


def actions(index: str, works: Iterable[IndexWork]) -> Iterator[dict]:
    for work in works:
        yield {"_index": index, "_id": str(work.work_id), "_source": work.model_dump(mode="json")}


def index_works(es: Elasticsearch, index: str, works: list[IndexWork], report: IndexReport) -> None:
    ok, errors = helpers.bulk(es, actions(index, works), chunk_size=500, raise_on_error=False)
    report.indexed += ok
    report.failed_ids += [int(next(iter(e.values()))["_id"]) for e in errors]


def build(es: Elasticsearch, rows: Iterable[dict], catalog: Catalog, version: str, move_alias: bool = True) -> IndexReport:
    index = create_index(es, version)
    report = IndexReport(index=index)
    works: list[IndexWork] = []
    for row in rows:
        report.read += 1
        try:
            works.append(to_index_work(row, catalog))
        except SkipWork as e:
            report.skipped[str(e)] += 1
            report.skipped_ids.append(row.get("workId"))
    index_works(es, index, works, report)
    es.indices.refresh(index=index)

    count = es.count(index=index)["count"]
    if report.failed_ids or count != len(works):
        log.error("색인 건수가 안 맞아 별칭을 옮기지 않음: 넣을 %d, 들어간 %d, 실패 %d", len(works), count, len(report.failed_ids))
        return report
    if move_alias:
        point_alias(es, index)
        report.alias_moved = True
    return report


def es_client(url: str) -> Elasticsearch:
    user, password = os.environ.get("STORIX_AI_ES_USER"), os.environ.get("STORIX_AI_ES_PASSWORD")
    return Elasticsearch(url, basic_auth=(user, password) if user and password else None)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="작품 덤프 → works_ai 전체 색인 (벡터 없이)")
    parser.add_argument("--dump", required=True, type=Path, help="works.jsonl (또는 .jsonl.gz)")
    parser.add_argument("--es", default=os.environ.get("STORIX_AI_ES_URL", "http://localhost:9200"))
    parser.add_argument("--catalog-file", type=Path, default=os.environ.get("STORIX_AI_CATALOG_FILE"),
                        help="BE enum 카탈로그 응답 JSON. 덤프와 같은 환경의 카탈로그를 쓴다")
    parser.add_argument("--version", default=datetime.now().strftime("%Y%m%d%H%M%S"))
    parser.add_argument("--no-alias", action="store_true", help="새 인덱스만 만들고 별칭은 그대로 둔다")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("elastic_transport").setLevel(logging.WARNING)

    if not args.catalog_file:
        parser.error("--catalog-file 또는 STORIX_AI_CATALOG_FILE 이 필요하다")
    catalog = load_catalog_file(Path(args.catalog_file))
    report = build(es_client(args.es), read_dump(args.dump.expanduser()), catalog, args.version,
                   move_alias=not args.no_alias)

    print(f"인덱스 {report.index}: 읽음 {report.read}, 색인 {report.indexed}, "
          f"건너뜀 {sum(report.skipped.values())}, 실패 {len(report.failed_ids)}")
    for reason, n in report.skipped.most_common():
        print(f"  건너뜀 {n}건: {reason}")
    print(f"별칭 {ALIAS} → {report.index}" if report.alias_moved else f"별칭 {ALIAS} 는 그대로")
    return 0 if not report.failed_ids and (report.alias_moved or args.no_alias) else 1


if __name__ == "__main__":
    sys.exit(main())
