from collections import defaultdict

from pymongo.collation import Collation
from pymongo.collection import Collection

from ebl.common.query.collation_identity import collation_safe_identity
from ebl.common.query.position_index import PositionIndex
from ebl.corpus.infrastructure.corpus_query_result_projection import CORPUS_QUERY_SORT
from ebl.corpus.infrastructure.corpus_sign_matcher import manuscript_streams
from ebl.transliteration.domain.transliteration_query import LinePattern

_COLLATION = Collation(locale="en", numericOrdering=True, alternate="shifted")
_IDENTITY = {
    "_sortName": "$name",
    "name": collation_safe_identity("$name"),
    "stage": 1,
    "textId": 1,
}


def corpus_order(source: Collection) -> dict[object, tuple]:
    # Let MongoDB compare names and stages with the same ICU collation as
    # a full build. Only chapter IDs are returned, never streams or lines.
    cursor = source.aggregate(
        [
            {"$project": _IDENTITY},
            {"$sort": CORPUS_QUERY_SORT},
            {"$project": {"_id": 1}},
        ],
        collation=_COLLATION,
    )
    return {doc["_id"]: (i,) for i, doc in enumerate(cursor)}


def build_corpus_index(source: Collection, keys: list | None = None) -> PositionIndex:
    index = PositionIndex()
    pipeline: list[dict] = [
        {
            "$project": {
                **_IDENTITY,
                "streams": manuscript_streams(),
                "lines.variants.manuscripts.manuscriptId": 1,
                "lines.variants.manuscripts.line.type": 1,
            }
        },
        {"$sort": CORPUS_QUERY_SORT},
    ]
    if keys is not None:
        pipeline.insert(0, {"$match": {"_id": {"$in": keys}}})
    for doc in source.aggregate(pipeline, collation=_COLLATION, allowDiskUse=True):
        if keys is not None and doc["_id"] not in keys:
            continue
        locations: dict = defaultdict(list)
        for i, line in enumerate(doc.get("lines") or []):
            for j, variant in enumerate(line.get("variants") or []):
                for manuscript in variant.get("manuscripts") or []:
                    key = manuscript.get("manuscriptId")
                    if (
                        isinstance(key, int)
                        and not isinstance(key, bool)
                        and (manuscript.get("line") or {}).get("type") == "TextLine"
                    ):
                        locations[key].append((i, j))
        index.keys.append(doc["_id"])
        if keys is None:
            index.order[doc["_id"]] = (len(index.documents),)
        for key, stream in doc.get("streams") or []:
            if stream:
                index.add_stream(
                    len(index.documents), stream, locations[key], mapped_only=True
                )
        index.documents.append(
            {"name": doc["_sortName"], "stage": doc["stage"], "textId": doc["textId"]}
        )
    return index


def corpus_page(
    index: PositionIndex, lines: tuple[LinePattern, ...], query: dict
) -> dict:
    # Matches across manuscripts collapse to distinct (line, variant) pairs.
    hits = [
        (order, set(part.expand(rows, len(lines))), document)
        for order, part, document, rows in index.matching_documents(lines)
    ]
    hits = [hit for hit in hits if hit[1]]
    hits.sort(key=lambda hit: (-len(hit[1]), hit[0]))
    offset = query.get("offset", 0)
    end = offset + query["limit"]
    items = []
    for _, pairs, document in hits[offset:end]:
        ordered = sorted(pairs)
        items.append(
            {
                **document,
                "lines": [p[0] for p in ordered],
                "variants": [p[1] for p in ordered],
                "matchCount": len(pairs),
            }
        )
    return {
        "items": items,
        "totalChapters": len(hits),
        "matchCountTotal": sum(len(pairs) for _, pairs, _ in hits),
        "isMatchCountTotalExact": True,
        "hasNextPage": end < len(hits),
    }
