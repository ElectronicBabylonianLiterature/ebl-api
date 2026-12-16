from pymongo.collection import Collection

from ebl.common.query.collation_identity import collation_safe_identity
from ebl.common.query.position_index import PositionIndex
from ebl.fragmentarium.infrastructure.canonical_signs import QUERY_COLLATION
from ebl.fragmentarium.infrastructure.queries import match_user_scopes
from ebl.transliteration.domain.transliteration_query import LinePattern


def build_fragment_index(source: Collection) -> PositionIndex:
    index = PositionIndex()
    pipeline = [
        {"$match": {**match_user_scopes(), "signs": {"$type": "string"}}},
        {
            "$project": {
                "museumNumber": 1,
                "signs": 1,
                "_sortKey": 1,
                "types": "$text.lines.type",
                "scriptKey": "$script.sortKey",
                "identity": collation_safe_identity("$_id"),
            }
        },
        {"$sort": {"scriptKey": 1, "_sortKey": 1, "identity": 1}},
    ]
    for doc in source.aggregate(pipeline, collation=QUERY_COLLATION, allowDiskUse=True):
        if not doc["signs"]:
            continue
        locations = [
            i for i, kind in enumerate(doc.get("types") or []) if kind == "TextLine"
        ]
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
        i: rows
        for i, rows in index.starts(lines).items()
        if index.locations[rows[0]] is not None
    }
    offset = query.get("offset", 0)
    page = sorted(starts)[offset : offset + query["limit"]]
    return {
        "items": [
            {
                **index.documents[i],
                "matchingLines": index.expand(starts[i], len(lines)),
                "matchCount": len(starts[i]),
            }
            for i in page
        ],
        "matchCountTotal": sum(map(len, starts.values())),
        "totalDocuments": len(starts),
        "isMatchCountTotalExact": True,
        "hasNextPage": None,
    }
