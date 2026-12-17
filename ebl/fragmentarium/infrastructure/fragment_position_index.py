from pymongo.collection import Collection

from ebl.common.query.collation_identity import collation_safe_identity
from ebl.common.query.position_index import PositionIndex
from ebl.fragmentarium.infrastructure.canonical_signs import QUERY_COLLATION
from ebl.fragmentarium.infrastructure.fragment_sign_matcher import fragment_line_types
from ebl.fragmentarium.infrastructure.queries import match_user_scopes
from ebl.transliteration.domain.transliteration_query import LinePattern


def build_fragment_index(source: Collection, keys: list | None = None) -> PositionIndex:
    index = PositionIndex()
    pipeline: list[dict] = [
        {
            "$match": {
                **match_user_scopes(),
                "$expr": {"$eq": [{"$type": "$signs"}, "string"]},
            }
        },
        {
            "$project": {
                "museumNumber": 1,
                "signs": 1,
                "_sortKey": 1,
                "types": fragment_line_types(),
                "scriptKey": "$script.sortKey",
                "identity": collation_safe_identity("$_id"),
            }
        },
        {"$sort": {"scriptKey": 1, "_sortKey": 1, "identity": 1}},
    ]
    if keys is not None:
        pipeline.insert(0, {"$match": {"_id": {"$in": keys}}})
    for doc in source.aggregate(pipeline, collation=QUERY_COLLATION, allowDiskUse=True):
        # Display collation can equate distinct museum numbers.
        if keys is not None and doc["_id"] not in keys:
            continue
        if not doc["signs"]:
            continue
        locations = [
            i for i, kind in enumerate(doc.get("types") or []) if kind == "TextLine"
        ]
        index.keys[doc["_id"]] = len(index.documents)
        index.add_stream(len(index.documents), doc["signs"], locations)
        index.documents.append(
            {"_id": doc["_id"], "museumNumber": doc.get("museumNumber")}
        )
    return index


def fragment_page(
    index: PositionIndex, lines: tuple[LinePattern, ...], query: dict
) -> dict:
    # The pipeline counts all starts, but omits a document when none of
    # its sign lines can be mapped to text. Mapped rows form a prefix.
    starts = {
        i: (part, rows)
        for i, part, rows in index.matching_documents(lines)
        if part.locations[rows[0]] is not None
    }
    offset = query.get("offset", 0)
    page = sorted(starts)[offset : offset + query["limit"]]
    return {
        "items": [
            {
                **index.documents[i],
                "matchingLines": part.expand(rows, len(lines)),
                "matchCount": len(rows),
            }
            for i in page
            for part, rows in [starts[i]]
        ],
        "matchCountTotal": sum(len(rows) for _, rows in starts.values()),
        "totalDocuments": len(starts),
        "isMatchCountTotalExact": True,
        "hasNextPage": None,
    }
