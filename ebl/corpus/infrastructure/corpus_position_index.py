from collections import defaultdict

from pymongo.collation import Collation
from pymongo.collection import Collection

from ebl.common.query.collation_identity import collation_safe_identity
from ebl.common.query.position_index import PositionIndex
from ebl.corpus.infrastructure.corpus_query_result_projection import CORPUS_QUERY_SORT
from ebl.corpus.infrastructure.corpus_sign_matcher import manuscript_streams
from ebl.transliteration.domain.transliteration_query import LinePattern


def build_corpus_index(source: Collection, keys: list | None = None) -> PositionIndex:
    index = PositionIndex()
    pipeline: list[dict] = [
        {
            "$project": {
                "_sortName": "$name",
                "name": collation_safe_identity("$name"),
                "stage": 1,
                "textId": 1,
                "streams": manuscript_streams(),
                "lines.variants.manuscripts.manuscriptId": 1,
                "lines.variants.manuscripts.line.type": 1,
            }
        },
        {"$sort": CORPUS_QUERY_SORT},
    ]
    if keys is not None:
        pipeline.insert(0, {"$match": {"_id": {"$in": keys}}})
    collation = Collation(locale="en", numericOrdering=True, alternate="shifted")
    for doc in source.aggregate(pipeline, collation=collation, allowDiskUse=True):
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
        index.keys[doc["_id"]] = len(index.documents)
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
        (i, set(part.expand(rows, len(lines))))
        for i, part, rows in index.matching_documents(lines)
    ]
    hits = [hit for hit in hits if hit[1]]
    hits.sort(key=lambda hit: (-len(hit[1]), hit[0]))
    offset = query.get("offset", 0)
    end = offset + query["limit"]
    items = []
    for i, pairs in hits[offset:end]:
        ordered = sorted(pairs)
        items.append(
            {
                **index.documents[i],
                "lines": [p[0] for p in ordered],
                "variants": [p[1] for p in ordered],
                "matchCount": len(pairs),
            }
        )
    return {
        "items": items,
        "totalChapters": len(hits),
        "matchCountTotal": sum(len(pairs) for _, pairs in hits),
        "isMatchCountTotalExact": True,
        "hasNextPage": end < len(hits),
    }
