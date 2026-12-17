"""Storage and capability checks for the Library sign and line index."""

import hashlib
import logging
from threading import Lock
from time import monotonic
from typing import Any, Mapping, Optional, Sequence

from bson import BSON
from bson.code import Code
from pymongo import ReadPreference
from pymongo.collation import Collation
from pymongo.collection import Collection
from pymongo.errors import ConnectionFailure, PyMongoError

from ebl.transliteration.domain.transliteration_query import LinePattern, as_pattern
from ebl.common.query.sign_positions import mandatory_signs

VERSION = 2
FIELD = "_canonicalSigns"
REVISION = "_signsRevision"
CODES = f"{FIELD}.codes"
INDEX = "fragment_canonical_sign_en_numeric_shifted"
QUERY_COLLATION = Collation(locale="en", numericOrdering=True, alternate="shifted")
INDEX_COLLATION = {
    "caseLevel": False,
    "caseFirst": "off",
    "strength": 3,
    "maxVariable": "punct",
    "normalization": False,
    "backwards": False,
    **QUERY_COLLATION.document,
}
WARNING_INTERVAL_SECONDS = 60
_last_warning: dict[str, float] = {}
_warning_lock = Lock()
logger = logging.getLogger(__name__)


def _line_postings(stream: str) -> dict[str, list[int]]:
    """One posting per matching sign line, even for repeated readings."""
    postings: dict[str, list[int]] = {}
    for ordinal, line in enumerate(stream.split("\n")):
        for reading in line.replace(" ", "/").split("/"):
            code = reading.rsplit("|", 1)[-1]
            if code:
                hits = postings.setdefault(code, [])
                if not hits or hits[-1] != ordinal:
                    hits.append(ordinal)
    return postings


def canonical_fields(signs: Optional[str]) -> dict:
    if signs is not None and (not isinstance(signs, str) or isinstance(signs, Code)):
        raise ValueError("Canonical signs require a BSON string or null.")
    stream = signs or ""
    postings = _line_postings(stream)
    codes = sorted(postings)
    revision = hashlib.sha256(stream.encode("utf-8")).hexdigest()
    return {
        REVISION: revision,
        FIELD: {
            "version": VERSION,
            "fromRevision": revision,
            "codes": codes,
            "lineNumbers": [postings[code] for code in codes],
        },
    }


def stored_with_signs(document: dict) -> dict:
    return {**document, **canonical_fields(document.get("signs"))}


def indexable(sign: str) -> bool:
    # Complex literal readings still use the same token matcher.
    return bool(sign) and not any(char in sign for char in "|/ \n")


def candidate_code(patterns: Sequence[LinePattern | str]) -> Optional[str]:
    if len(patterns) == 1:
        line = as_pattern(patterns[0])
        if len(line) == 1 and line[0].op == "sign" and indexable(line[0].text):
            return line[0].text
    return None


def indexed_rows(code: str) -> dict:
    # Equality in the multikey index is a superset under the display collation.
    # Check the bytes too, so ABZ01 and ABZ1 cannot share results.
    codes = "$" + CODES
    sign = {"$literal": code}
    matching = {
        "$filter": {
            "input": {"$range": [0, {"$size": codes}]},
            "as": "i",
            "cond": {
                "$let": {
                    "vars": {"key": {"$arrayElemAt": [codes, "$$i"]}},
                    "in": {
                        "$and": [
                            {"$eq": [{"$strLenBytes": "$$key"}, len(code.encode())]},
                            {"$eq": [{"$indexOfBytes": ["$$key", sign]}, 0]},
                        ]
                    },
                }
            },
        }
    }
    return {
        "$let": {
            "vars": {"indices": matching},
            "in": {
                "$cond": [
                    {"$gt": [{"$size": "$$indices"}, 0]},
                    {
                        "$arrayElemAt": [
                            "$" + FIELD + ".lineNumbers",
                            {"$first": "$$indices"},
                        ]
                    },
                    [],
                ]
            },
        }
    }


def _row_codes(stream: dict) -> dict:
    return {
        "$map": {
            "input": {"$split": [stream, "\n"]},
            "as": "line",
            "in": {
                "$map": {
                    "input": {
                        "$split": [
                            {
                                "$replaceAll": {
                                    "input": "$$line",
                                    "find": " ",
                                    "replacement": "/",
                                }
                            },
                            "/",
                        ]
                    },
                    "as": "reading",
                    "in": {"$last": {"$split": ["$$reading", "|"]}},
                }
            },
        }
    }


def _valid_postings(stream: dict) -> dict:
    """Prove exact coverage without scanning every line for every code.

    Strictly increasing row ordinals and distinct non-empty codes make each
    stored (code, row) pair unique. Every pair must exist in the source.
    Equal cardinalities then rule out missing pairs.
    """
    codes = "$" + CODES
    postings = "$" + FIELD + ".lineNumbers"
    source_count = {
        "$sum": {
            "$map": {
                "input": "$$rows",
                "as": "row",
                "in": {"$size": {"$setDifference": ["$$row", [""]]}},
            }
        }
    }
    stored_count = {
        "$sum": {
            "$map": {
                "input": postings,
                "as": "hits",
                "in": {"$size": "$$hits"},
            }
        }
    }
    # A rejected ordinal becomes the sentinel size. It cannot be followed
    # by any larger valid ordinal, so the entire list stays rejected.
    size = {"$size": "$$rows"}
    last = {
        "$reduce": {
            "input": "$$hits",
            "initialValue": -1,
            "in": {
                "$cond": [
                    {
                        "$and": [
                            {"$eq": [{"$type": "$$this"}, "int"]},
                            {"$gt": ["$$this", "$$value"]},
                            {"$lt": ["$$this", size]},
                        ]
                    },
                    {
                        "$cond": [
                            {"$in": ["$$code", {"$arrayElemAt": ["$$rows", "$$this"]}]},
                            "$$this",
                            size,
                        ]
                    },
                    size,
                ]
            },
        }
    }
    valid_lists = {
        "$allElementsTrue": [
            {
                "$map": {
                    "input": {"$range": [0, {"$size": codes}]},
                    "as": "i",
                    "in": {
                        "$let": {
                            "vars": {
                                "hits": {"$arrayElemAt": [postings, "$$i"]},
                                "code": {"$arrayElemAt": [codes, "$$i"]},
                            },
                            "in": {
                                "$and": [
                                    {"$eq": [{"$type": "$$code"}, "string"]},
                                    {"$ne": ["$$code", ""]},
                                    {"$gt": [{"$size": "$$hits"}, 0]},
                                    {"$lt": [last, size]},
                                ]
                            },
                        }
                    },
                }
            },
        ]
    }
    return {
        "$let": {
            "vars": {"rows": _row_codes(stream)},
            "in": {
                "$and": [
                    {"$eq": [{"$size": codes}, {"$size": {"$setUnion": [codes, []]}}]},
                    {"$eq": [{"$size": codes}, {"$size": postings}]},
                    {"$eq": [source_count, stored_count]},
                    valid_lists,
                ]
            },
        }
    }


def write_validator(ready: bool) -> dict:
    """Require the current reading set and exact line ordinals on direct writes."""
    stream_type = {"$type": "$signs"}
    stream = {"$cond": [{"$eq": [stream_type, "string"]}, "$signs", ""]}
    valid = {
        "$and": [
            {"$in": [stream_type, ["string", "null", "missing"]]},
            {"$eq": [{"$type": "$" + REVISION}, "string"]},
            {"$eq": ["$" + REVISION, "$" + FIELD + ".fromRevision"]},
            {"$eq": [{"$type": "$" + FIELD + ".version"}, "int"]},
            {"$eq": ["$" + FIELD + ".version", VERSION]},
            {
                "$cond": [
                    {
                        "$and": [
                            {"$isArray": "$" + CODES},
                            {"$isArray": "$" + FIELD + ".lineNumbers"},
                        ]
                    },
                    _valid_postings(stream),
                    False,
                ]
            },
        ]
    }
    return (
        {"$expr": {"$and": [valid, {"$literal": True}]}} if ready else {"$expr": valid}
    )


def has_write_guard(options: Mapping[str, Any], ready: bool) -> bool:
    return (
        BSON.encode(options.get("validator") or {})
        == BSON.encode(write_validator(ready))
        and options.get("validationLevel", "strict") == "strict"
        and options.get("validationAction", "error") == "error"
        and options.get("collation", {}).get("locale", "simple") == "simple"
    )


def has_index(collection: Collection) -> bool:
    index = collection.index_information().get(INDEX, {})
    collation = dict(index.get("collation", {}))
    collation.pop("version", None)
    return (
        index.get("key") == [(CODES, 1)]
        and not index.get("hidden")
        and not index.get("partialFilterExpression")
        and collation == INDEX_COLLATION
    )


def _warn_fallback(reason: str) -> None:
    with _warning_lock:
        now = monotonic()
        previous = _last_warning.get(reason)
        if previous is not None and now - previous < WARNING_INTERVAL_SECONDS:
            return
        _last_warning[reason] = now
    logger.warning("Canonical sign search is using the full pipeline: %s", reason)


def candidate_stages(
    collection: Collection, patterns: Sequence[LinePattern | str]
) -> list[dict]:
    codes = [
        term
        for term in mandatory_signs([as_pattern(p) for p in patterns])
        if indexable(term)
    ]
    if not codes:
        return []
    if collection.read_preference != ReadPreference.PRIMARY:
        _warn_fallback("read preference permits secondary reads")
        return []
    try:
        if not has_write_guard(collection.options(), ready=True):
            _warn_fallback("collection write guard is not ready")
        elif not has_index(collection):
            _warn_fallback("canonical index is missing or incompatible")
        else:
            return [
                {"$match": {CODES: codes[0] if len(codes) == 1 else {"$all": codes}}}
            ]
    except ConnectionFailure:
        raise
    except PyMongoError:
        _warn_fallback("collection metadata could not be inspected")
    return []
