from collections import defaultdict

from pymongo.collation import Collation
from pymongo.collection import Collection

from ebl.common.query.collation_identity import collation_safe_identity
from ebl.common.query.position_index import PositionIndex
from ebl.corpus.infrastructure.corpus_query_result_projection import CORPUS_QUERY_SORT
from ebl.transliteration.domain.transliteration_query import LinePattern


def build_corpus_index(source: Collection) -> PositionIndex:
    index = PositionIndex()
    pipeline = [
        {
            "$project": {
                "_sortName": "$name",
                "name": collation_safe_identity("$name"),
                "stage": 1,
                "textId": 1,
                "streams": {"$zip": {"inputs": ["$manuscripts.id", "$signs"]}},
                "lines.variants.manuscripts.manuscriptId": 1,
                "lines.variants.manuscripts.line.type": 1,
            }
        },
        {"$sort": CORPUS_QUERY_SORT},
    ]
    collation = Collation(locale="en", numericOrdering=True, alternate="shifted")
    for doc in source.aggregate(pipeline, collation=collation, allowDiskUse=True):
        locations: dict = defaultdict(list)
        for i, line in enumerate(doc.get("lines") or []):
            for j, variant in enumerate(line.get("variants") or []):
                for manuscript in variant.get("manuscripts") or []:
                    if (manuscript.get("line") or {}).get("type") == "TextLine":
                        locations[manuscript["manuscriptId"]].append((i, j))
        for key, stream in doc.get("streams") or []:
            if isinstance(stream, str) and stream:
                index.add_stream(len(index.documents), stream, locations[key])
        index.documents.append(
            {"name": doc["_sortName"], "stage": doc["stage"], "textId": doc["textId"]}
        )
    return index


def corpus_page(
    index: PositionIndex, lines: tuple[LinePattern, ...], query: dict
) -> dict:
    # Matches across manuscripts collapse to distinct (line, variant) pairs.
    hits = [
        (i, set(index.expand(rows, len(lines))))
        for i, rows in index.starts(lines).items()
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
