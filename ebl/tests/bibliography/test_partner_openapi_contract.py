"""The checked-in partner OpenAPI document describes the accepted entry."""

from pathlib import Path
from typing import Any, cast

import yaml

from ebl.bibliography.domain.bibliography_entry import PARTNER_CSL_JSON_SCHEMA
from ebl.bibliography.domain.csl_json_fields import (
    CSL_TYPES,
    DATE_SCHEMA,
    NAME_SCHEMA,
)

OPENAPI_PATH = (
    Path(__file__).parents[3] / "docs" / "openapi" / "ebl-partner-bibliography.v1.yaml"
)


def openapi_schemas() -> dict[str, Any]:
    document = yaml.safe_load(OPENAPI_PATH.read_text(encoding="utf-8"))
    return document["components"]["schemas"]


def partner_properties() -> dict[str, Any]:
    return cast(dict[str, Any], PARTNER_CSL_JSON_SCHEMA["properties"])


def test_openapi_entry_lists_every_accepted_property() -> None:
    entry = openapi_schemas()["BibliographyEntry"]

    assert list(entry["properties"]) == list(partner_properties())
    assert entry["required"] == PARTNER_CSL_JSON_SCHEMA["required"]
    assert entry["additionalProperties"] is False


def test_openapi_entry_lists_every_accepted_type() -> None:
    entry = openapi_schemas()["BibliographyEntry"]

    assert entry["properties"]["type"]["enum"] == list(CSL_TYPES)


def test_openapi_name_and_date_match_the_server_schema() -> None:
    schemas = openapi_schemas()

    for name, schema in (("CslName", NAME_SCHEMA), ("CslDate", DATE_SCHEMA)):
        expected = cast(dict[str, Any], schema["properties"])
        assert list(schemas[name]["properties"]) == list(expected)


def test_openapi_entry_accepts_the_csl_1_0_2_citation_key() -> None:
    properties = openapi_schemas()["BibliographyEntry"]["properties"]

    assert properties["citation-key"] == {"type": "string"}
