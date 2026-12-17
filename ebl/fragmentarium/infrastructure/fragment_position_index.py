from math import isfinite

from pymongo.collation import Collation
from pymongo.collection import Collection

from ebl.common.query.collation_identity import collation_safe_identity
from ebl.common.query.position_index import PositionIndex
from ebl.fragmentarium.infrastructure.canonical_signs import QUERY_COLLATION
from ebl.fragmentarium.infrastructure.fragment_sign_matcher import fragment_line_types
from ebl.fragmentarium.infrastructure.queries import match_user_scopes
from ebl.transliteration.domain.transliteration_query import LinePattern


def _sort_component(value: object) -> tuple:
    # Legacy period keys include empty strings and decimal digits. MongoDB
    # sorts strings after all numbers, with numericOrdering inside strings.
    if value is None:
        return (0,)
    if (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and isfinite(value)
    ):
        return (1, value)
    if isinstance(value, str):
        if not value:
            return (2, -1)
        if value.isascii() and value.isdigit() and len(value) <= 18:
            return (2, int(value))
    raise ValueError("Unsupported fragment sort key")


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
    ]
    if keys is None:
        pipeline.append({"$sort": {"scriptKey": 1, "_sortKey": 1, "identity": 1}})
    else:
        pipeline.insert(0, {"$match": {"_id": {"$in": keys}}})
    # Patch reads need exact IDs and the ordinary _id index. Display
    # collation would both conflate museum numbers and force a scan.
    collation = QUERY_COLLATION if keys is None else Collation("simple")
    previous: tuple | None = None
    for doc in source.aggregate(pipeline, collation=collation, allowDiskUse=True):
        if not doc["signs"]:
            continue
        locations = [
            i for i, kind in enumerate(doc.get("types") or []) if kind == "TextLine"
        ]
        index.keys.append(doc["_id"])
        # MongoDB orders null before numbers, and compares the field name
        # of the escaped identity object bytewise even under display collation.
        order = (
            _sort_component(doc.get("scriptKey")),
            _sort_component(doc.get("_sortKey")),
            next(iter(doc["identity"])),
        )
        # A patch is an unordered exact-ID read. Only a full build uses
        # MongoDB's numeric display collation as an independent order check.
        if keys is None and previous is not None and order <= previous:
            raise ValueError("Fragment order disagrees with MongoDB")
        previous = order
        index.order[doc["_id"]] = order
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
    starts = [
        (order, part, document, rows)
        for order, part, document, rows in index.matching_documents(lines)
        if part.locations[rows[0]] is not None
    ]
    offset = query.get("offset", 0)
    starts.sort(key=lambda hit: hit[0])
    page = starts[offset : offset + query["limit"]]
    return {
        "items": [
            {
                **document,
                "matchingLines": part.expand(rows, len(lines)),
                "matchCount": len(rows),
            }
            for _, part, document, rows in page
        ],
        "matchCountTotal": sum(len(rows) for _, _, _, rows in starts),
        "totalDocuments": len(starts),
        "isMatchCountTotalExact": True,
        "hasNextPage": None,
    }
