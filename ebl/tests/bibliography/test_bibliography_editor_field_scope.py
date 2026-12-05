"""The schema accepts only what the editor can round-trip.

The bibliography editor passes every entry through Citation.js 0.6.9
`clean()` before it submits it, which drops any field outside that release's
CSL field table. A metadata update replaces client-editable fields, so a
field the API accepts but the editor drops would be deleted on the next edit.
"""

from typing import Any, cast

import falcon
import jsonschema
import pytest
from falcon import testing
from pymongo.database import Database

from ebl.bibliography.application.server_owned_fields import (
    CLIENT_EDITABLE_BIBLIOGRAPHY_FIELDS,
)
from ebl.bibliography.domain.bibliography_entry import CSL_JSON_SCHEMA
from ebl.bibliography.domain.csl_json_fields import CSL_TYPES, CUSTOM_FIELD_SCHEMA
from ebl.tests.factories.bibliography import BibliographyEntryFactory

CITATION_JS_0_6_9_FIELDS = frozenset(
    """
    author chair collection-editor compiler composer container-author
    contributor curator director editor editorial-director executive-producer
    guest host interviewer illustrator narrator organizer original-author
    performer producer reviewed-author recipient script-writer series-creator
    translator accessed available-date container event-date issued
    original-date submitted type categories custom id language
    journalAbbreviation shortTitle abstract annote archive archive_collection
    archive_location archive-place authority call-number chapter-number
    citation-number citation-key citation-label collection-number
    collection-title container-title container-title-short dimensions division
    DOI edition event event-title event-place first-reference-note-number genre
    ISBN ISSN issue jurisdiction keyword locator medium note number
    number-of-pages number-of-volumes original-publisher
    original-publisher-place original-title page page-first part-number
    part-title PMCID PMID printing publisher publisher-place references
    reviewed-title reviewed-genre scale section source status supplement title
    title-short URL version volume volume-title volume-title-short year-suffix
    """.split()
)

CITATION_JS_0_6_9_TYPES = frozenset(
    """
    article article-journal article-magazine article-newspaper bill book
    broadcast chapter classic collection dataset document entry
    entry-dictionary entry-encyclopedia event figure graphic hearing interview
    legal_case legislation manuscript map motion_picture musical_score pamphlet
    paper-conference patent performance periodical personal_communication post
    post-weblog regulation report review review-book software song speech
    standard thesis treaty webpage
    """.split()
)


def test_every_client_editable_field_survives_the_editor() -> None:
    assert CLIENT_EDITABLE_BIBLIOGRAPHY_FIELDS <= CITATION_JS_0_6_9_FIELDS


def test_every_accepted_type_survives_the_editor() -> None:
    assert set(CSL_TYPES) <= CITATION_JS_0_6_9_TYPES


@pytest.mark.parametrize(
    "custom",
    [
        {"S2ID": "c7c4c7b6f5"},
        {"count": 3},
        {"reviewed": True},
        {"tags": ["lexical", "Ur III"]},
        {"pages": [1, 2]},
        {},
    ],
)
def test_custom_accepts_scalars_and_homogeneous_arrays(custom: dict) -> None:
    jsonschema.validate(custom, CUSTOM_FIELD_SCHEMA)


@pytest.mark.parametrize(
    "custom",
    [
        {"nested": {"S2ID": "x"}},
        {"mixed": ["a", 1]},
        {"objects": [{"a": "b"}]},
        {"empty": None},
        {"$where": "x"},
        {"a.b": "x"},
        {"a\x00b": "x"},
        {"": "x"},
    ],
)
def test_custom_rejects_unsupported_shapes(custom: dict) -> None:
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(custom, CUSTOM_FIELD_SCHEMA)


def test_the_stored_schema_uses_the_constrained_custom_field() -> None:
    properties = cast(dict[str, Any], CSL_JSON_SCHEMA["properties"])

    assert properties["custom"] == CUSTOM_FIELD_SCHEMA


def test_a_custom_field_round_trips(client: testing.TestClient) -> None:
    entry = BibliographyEntryFactory.build(custom={"S2ID": "c7c4c7b6f5"})

    result = cast(testing.Result, client.simulate_post("/bibliography", json=entry))
    response = cast(testing.Result, client.simulate_get(f"/bibliography/{entry['id']}"))

    assert result.status == falcon.HTTP_CREATED
    assert cast(dict, response.json) == entry


def test_a_custom_key_bson_cannot_encode_is_a_bad_request(
    client: testing.TestClient, database: Database
) -> None:
    entry = BibliographyEntryFactory.build(custom={"a\x00b": "x"})

    result = cast(testing.Result, client.simulate_post("/bibliography", json=entry))

    assert result.status == falcon.HTTP_BAD_REQUEST
    assert database["bibliography"].count_documents({}) == 0
