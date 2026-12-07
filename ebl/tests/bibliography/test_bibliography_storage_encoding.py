"""A schema-valid entry that BSON cannot encode is a 422, never a 500."""

import json
from typing import cast

import falcon
import pytest
from falcon import testing
from pymongo.database import Database

from ebl.bibliography.application.bibliography import Bibliography
from ebl.tests.factories.bibliography import BibliographyEntryFactory
from ebl.users.domain.user import User

LONE_SURROGATE = json.loads('"\\ud800"')
UNENCODABLE_FIELDS = {
    "lone surrogate in an older field": {"publisher": f"Brill{LONE_SURROGATE}"},
    "lone surrogate in a custom value": {"custom": {"S2ID": LONE_SURROGATE}},
    "lone surrogate in a custom key": {"custom": {LONE_SURROGATE: "x"}},
    "integer over 64 bits in an older field": {"volume": 2**64},
    "integer over 64 bits in a custom value": {"custom": {"count": 2**64}},
}
FIELD_CASES = pytest.mark.parametrize(
    "fields", list(UNENCODABLE_FIELDS.values()), ids=list(UNENCODABLE_FIELDS)
)


def post(client: testing.TestClient, path: str, entry: dict) -> testing.Result:
    body = json.dumps(entry, ensure_ascii=True)
    return cast(testing.Result, client.simulate_post(path, body=body))


@FIELD_CASES
def test_internal_create_is_unprocessable(
    fields: dict, client: testing.TestClient, database: Database
) -> None:
    entry = BibliographyEntryFactory.build(**fields)

    result = post(client, "/bibliography", entry)

    assert result.status == falcon.HTTP_UNPROCESSABLE_ENTITY
    assert database["bibliography"].count_documents({}) == 0


@FIELD_CASES
def test_internal_update_is_unprocessable(
    fields: dict,
    client: testing.TestClient,
    bibliography: Bibliography,
    user: User,
) -> None:
    stored_entry = BibliographyEntryFactory.build()
    bibliography.create(stored_entry, user)

    result = post(
        client, f"/bibliography/{stored_entry['id']}", {**stored_entry, **fields}
    )

    assert result.status == falcon.HTTP_UNPROCESSABLE_ENTITY
    assert bibliography.find(stored_entry["id"]) == stored_entry


@FIELD_CASES
def test_partner_create_is_unprocessable(
    fields: dict, client: testing.TestClient, database: Database
) -> None:
    entry = BibliographyEntryFactory.build(**fields)
    entry.pop("id")

    result = post(client, "/api/v1/bibliography", entry)

    assert result.status == falcon.HTTP_UNPROCESSABLE_ENTITY
    assert database["bibliography"].count_documents({}) == 0


@FIELD_CASES
def test_partner_update_is_unprocessable(
    fields: dict,
    client: testing.TestClient,
    bibliography: Bibliography,
    user: User,
) -> None:
    stored_entry = BibliographyEntryFactory.build()
    bibliography.create(stored_entry, user)

    result = post(
        client,
        f"/api/v1/bibliography/{stored_entry['id']}",
        {**stored_entry, **fields},
    )

    assert result.status == falcon.HTTP_UNPROCESSABLE_ENTITY
    assert bibliography.find(stored_entry["id"]) == stored_entry
