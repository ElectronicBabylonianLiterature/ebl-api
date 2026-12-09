"""Storage and capability checks for the Library single-sign candidate index."""

import hashlib
import os
import re
from typing import Any, Mapping, Optional, Sequence

from pymongo import ReadPreference
from pymongo.collation import Collation
from pymongo.collection import Collection
from pymongo.errors import PyMongoError


VERSION = 1
FIELD = "_canonicalSigns"
REVISION = "_signsRevision"
CODES = f"{FIELD}.codes"
INDEX = "fragment_canonical_sign_en_numeric_shifted"
QUERY_COLLATION = Collation(locale="en", numericOrdering=True, alternate="shifted")
CODE = re.compile(r"ABZ[0-9]+[A-Za-z]*")
PREFIX = r"(?<![^|\s])(\S+\/)*"
SUFFIX = r"(?![^\s\/])"


def canonical_fields(signs: Optional[str]) -> dict:
    # The authoritative regex checks boundaries, alternatives, lines and positions.
    # Substrings give a conservative superset, including on legacy sign streams.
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
    # Preparation and reconciled states enforce identical writes. Only the CLI
    # publishes the latter after the collection has passed its coverage scan.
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
    collation = index.get("collation", {})
    return (
        index.get("key") == [(CODES, 1)]
        and not index.get("hidden")
        and not index.get("partialFilterExpression")
        and all(collation.get(k) == v for k, v in QUERY_COLLATION.document.items())
    )


def candidate_stages(collection: Collection, patterns: Sequence[str]) -> list[dict]:
    enabled = os.environ.get("EBL_CANONICAL_SIGN_READS", "")
    if not enabled or collection.read_preference != ReadPreference.PRIMARY:
        return []
    code = candidate_code(patterns)
    if not code or code not in enabled.split(","):
        return []
    try:
        if has_write_guard(collection.options(), ready=True) and has_index(collection):
            return [{"$match": {CODES: code}}]
    except PyMongoError:
        # Metadata permissions and availability are optional for ordinary reads.
        pass
    return []
