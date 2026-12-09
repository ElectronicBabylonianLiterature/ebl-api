"""Storage and capability checks for the Library single-sign candidate index."""

import hashlib
import logging
import os
import re
from threading import Lock
from time import monotonic
from typing import Any, Mapping, Optional, Sequence

from bson.code import Code
from pymongo import ReadPreference
from pymongo.collation import Collation
from pymongo.collection import Collection
from pymongo.errors import ConnectionFailure, PyMongoError

VERSION = 1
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
CODE = re.compile(r"ABZ[0-9]+[A-Za-z]*")
PREFIX = r"(?<![^|\s])(\S+\/)*"
SUFFIX = r"(?![^\s\/])"


def canonical_fields(signs: Optional[str]) -> dict:
    if signs is not None and (not isinstance(signs, str) or isinstance(signs, Code)):
        raise ValueError("Canonical signs require a BSON string or null.")
    stream = signs or ""
    revision = hashlib.sha256(stream.encode("utf-8")).hexdigest()
    return {
        REVISION: revision,
        FIELD: {
            "version": VERSION,
            "fromRevision": revision,
            "codes": sorted(set(CODE.findall(stream))),
        },
    }


def stored_with_signs(document: dict) -> dict:
    return {**document, **canonical_fields(document.get("signs"))}


def candidate_code(patterns: Sequence[str]) -> Optional[str]:
    if len(patterns) != 1:
        return None
    pattern = patterns[0]
    code = pattern.removeprefix(PREFIX).removesuffix(SUFFIX)
    return code if CODE.fullmatch(code) and pattern == PREFIX + code + SUFFIX else None


def write_validator(ready: bool) -> dict:
    """Verify stored candidates on all writes, including direct updates."""
    stream_type = {"$type": "$signs"}
    matches = {
        "$regexFindAll": {
            "input": {"$cond": [{"$eq": [stream_type, "string"]}, "$signs", ""]},
            "regex": CODE.pattern,
        }
    }
    valid = {
        "$and": [
            {"$in": [stream_type, ["string", "null", "missing"]]},
            {"$eq": [{"$type": "$" + REVISION}, "string"]},
            {"$eq": ["$" + REVISION, "$" + FIELD + ".fromRevision"]},
            {"$eq": ["$" + FIELD + ".version", VERSION]},
            {
                "$cond": [
                    {"$isArray": "$" + CODES},
                    {
                        "$setEquals": [
                            "$" + CODES,
                            {"$map": {"input": matches, "in": "$$this.match"}},
                        ]
                    },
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
        options.get("validator") == write_validator(ready)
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


def candidate_stages(collection: Collection, patterns: Sequence[str]) -> list[dict]:
    enabled = os.environ.get("EBL_CANONICAL_SIGN_READS", "")
    if not enabled:
        return []
    code = candidate_code(patterns)
    if not code or code not in enabled.split(","):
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
            return [{"$match": {CODES: code}}]
    except ConnectionFailure:
        raise
    except PyMongoError:
        _warn_fallback("collection metadata could not be inspected")
    return []
