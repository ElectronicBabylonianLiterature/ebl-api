from copy import deepcopy
from typing import Any, cast

from ebl.bibliography.domain.csl_json_fields import (
    CSL_TYPES,
    CUSTOM_FIELD_SCHEMA,
    DATE_SCHEMA,
    NAME_SCHEMA,
    NAME_VARIABLES,
)

BIBLIOGRAPHY_ALIAS_SCHEMA = {
    "type": "object",
    "description": (
        "Trusted legacy alias shape. Partner APIs do not accept this field; "
        "server-owned partner aliases are built by the application layer. "
        "Optional metadata remains supported for curated and migration records "
        "with minimal alias objects. Lookup uses value/normalizedValue when "
        "present; missing type, source, or status is not a fully validated alias "
        "lifecycle. Future tightening may require a migration."
    ),
    "properties": {
        "value": {"type": "string"},
        "normalizedValue": {"type": "string"},
        "type": {"type": "string"},
        "source": {"type": "string"},
        "status": {"type": "string"},
    },
    "required": ["value"],
    "additionalProperties": False,
}

SERVER_OWNED_BIBLIOGRAPHY_FIELDS = frozenset(
    "aliases citationKey deprecated redirectTo".split()
)

CSL_JSON_SCHEMA = {
    "type": "object",
    "properties": {
        "type": {
            "type": "string",
            "enum": list(CSL_TYPES),
        },
        "id": {"type": "string", "pattern": r"^[^/]+$"},
        "citationKey": {"type": "string"},
        "aliases": {"type": "array", "items": BIBLIOGRAPHY_ALIAS_SCHEMA},
        "deprecated": {"type": "boolean"},
        "redirectTo": {"type": ["string", "null"]},
        "categories": {"type": "array", "items": {"type": "string"}},
        "language": {"type": "string"},
        "journalAbbreviation": {"type": "string"},
        "shortTitle": {"type": "string"},
        **{name: {"type": "array", "items": NAME_SCHEMA} for name in NAME_VARIABLES},
        "accessed": DATE_SCHEMA,
        "available-date": DATE_SCHEMA,
        "container": DATE_SCHEMA,
        "event-date": DATE_SCHEMA,
        "issued": DATE_SCHEMA,
        "original-date": DATE_SCHEMA,
        "submitted": DATE_SCHEMA,
        "abstract": {"type": "string"},
        "annote": {"type": "string"},
        "archive": {"type": "string"},
        "archive_collection": {"type": "string"},
        "archive_location": {"type": "string"},
        "archive-place": {"type": "string"},
        "authority": {"type": "string"},
        "call-number": {"type": "string"},
        "chapter-number": {"type": "string"},
        "citation-number": {"type": "string"},
        "citation-label": {"type": "string"},
        "citation-key": {"type": "string"},
        "collection-number": {"type": "string"},
        "collection-title": {"type": "string"},
        "container-title": {"type": "string"},
        "container-title-short": {"type": "string"},
        "dimensions": {"type": "string"},
        "division": {"type": "string"},
        "DOI": {"type": "string"},
        "edition": {"type": ["string", "number"]},
        "event": {"type": "string"},
        "event-place": {"type": "string"},
        "event-title": {"type": "string"},
        "first-reference-note-number": {"type": "string"},
        "genre": {"type": "string"},
        "ISBN": {"type": "string"},
        "ISSN": {"type": "string"},
        "issue": {"type": ["string", "number"]},
        "jurisdiction": {"type": "string"},
        "keyword": {"type": "string"},
        "locator": {"type": "string"},
        "medium": {"type": "string"},
        "note": {"type": "string"},
        "number": {"type": ["string", "number"]},
        "number-of-pages": {"type": "string"},
        "number-of-volumes": {"type": ["string", "number"]},
        "original-publisher": {"type": "string"},
        "original-publisher-place": {"type": "string"},
        "original-title": {"type": "string"},
        "page": {"type": "string"},
        "page-first": {"type": "string"},
        "part-number": {"type": ["string", "number"]},
        "part-title": {"type": "string"},
        "PMCID": {"type": "string"},
        "PMID": {"type": "string"},
        "printing": {"type": "string"},
        "publisher": {"type": "string"},
        "publisher-place": {"type": "string"},
        "references": {"type": "string"},
        "reviewed-genre": {"type": "string"},
        "reviewed-title": {"type": "string"},
        "scale": {"type": "string"},
        "section": {"type": "string"},
        "source": {"type": "string"},
        "status": {"type": "string"},
        "supplement": {"type": ["string", "number"]},
        "title": {"type": "string"},
        "title-short": {"type": "string"},
        "URL": {"type": "string"},
        "version": {"type": "string"},
        "volume": {"type": ["string", "number"]},
        "volume-title": {"type": "string"},
        "volume-title-short": {"type": "string"},
        "year-suffix": {"type": "string"},
        "custom": CUSTOM_FIELD_SCHEMA,
    },
    "required": ["type", "id"],
    "allOf": [
        {
            "if": {
                "properties": {"deprecated": {"const": True}},
                "required": ["deprecated"],
            },
            "then": {
                "properties": {"redirectTo": {"type": "string", "minLength": 1}},
                "required": ["redirectTo"],
            },
        }
    ],
    "additionalProperties": False,
}

PARTNER_CSL_JSON_SCHEMA = {
    **{key: value for key, value in CSL_JSON_SCHEMA.items() if key != "allOf"},
    "properties": {
        key: {"type": "string"} if key == "id" else deepcopy(value)
        for key, value in cast(dict[str, Any], CSL_JSON_SCHEMA["properties"]).items()
        if key not in SERVER_OWNED_BIBLIOGRAPHY_FIELDS
    },
    "required": ["type"],
}

DUPLICATE_OVERRIDE_JSON_SCHEMA = {
    "type": "object",
    "properties": {
        "bibliographyEntry": CSL_JSON_SCHEMA,
        "override": {
            "type": "object",
            "properties": {
                "reason": {"type": "string"},
                "reviewedCandidateIds": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                },
            },
            "required": ["reason", "reviewedCandidateIds"],
            "additionalProperties": False,
        },
    },
    "required": ["bibliographyEntry", "override"],
    "additionalProperties": False,
}

PARTNER_DUPLICATE_OVERRIDE_JSON_SCHEMA = {
    **DUPLICATE_OVERRIDE_JSON_SCHEMA,
    "properties": {
        **deepcopy(cast(dict[str, Any], DUPLICATE_OVERRIDE_JSON_SCHEMA["properties"])),
        "bibliographyEntry": deepcopy(PARTNER_CSL_JSON_SCHEMA),
    },
    "required": list(cast(list, DUPLICATE_OVERRIDE_JSON_SCHEMA["required"])),
}
