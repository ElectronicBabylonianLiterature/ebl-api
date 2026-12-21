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
from ebl.fragmentarium.infrastructure.canonical_postings import valid_postings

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
    return bool(sign) and not any(char in sign for char in "|/ \n")


def candidate_code(patterns: Sequence[LinePattern] | Sequence[str]) -> Optional[str]:
    if len(patterns) == 1:
        line = as_pattern(patterns[0])
        if len(line) == 1 and line[0].op == "sign" and indexable(line[0].text):
            return line[0].text
    return None


def indexed_rows(code: str) -> dict:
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
                    valid_postings(stream, "$" + CODES, "$" + FIELD + ".lineNumbers"),
                    False,
                ]
            },
        ]
    }
    return (
        {"$expr": {"$and": [valid, {"$literal": True}]}} if ready else {"$expr": valid}
    )


def has_write_guard(options: Mapping[str, Any], ready: bool) -> bool:
    if BSON.encode(options.get("validator") or {}) != BSON.encode(
        write_validator(ready)
    ):
        return False
    return (
        options.get("validationLevel", "strict") == "strict"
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
    collection: Collection, patterns: Sequence[LinePattern] | Sequence[str]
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
