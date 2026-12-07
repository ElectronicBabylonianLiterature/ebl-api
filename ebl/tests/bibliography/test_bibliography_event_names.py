"""An entry never carries two different event names.

The editor's Citation.js 0.6.9 `upgradeCsl` copies `event` over
`event-title`, so an entry holding both with different values would lose
`event-title` the next time anyone edits an unrelated field.
"""

import json
from typing import cast

import falcon
from falcon import testing
from pymongo.database import Database

from ebl.bibliography.application.bibliography import Bibliography
from ebl.tests.bibliography.citation_js_editor_model import edit_in_editor
from ebl.tests.factories.bibliography import BibliographyEntryFactory
from ebl.users.domain.user import User

CONFLICTING_EVENT_NAMES = {"event": "Conference A", "event-title": "Conference B"}


def post(client: testing.TestClient, path: str, entry: dict) -> testing.Result:
    return cast(testing.Result, client.simulate_post(path, body=json.dumps(entry)))


def test_internal_create_rejects_conflicting_event_names(
    client: testing.TestClient, database: Database
) -> None:
    entry = BibliographyEntryFactory.build(**CONFLICTING_EVENT_NAMES)

    result = post(client, "/bibliography", entry)

    assert result.status == falcon.HTTP_UNPROCESSABLE_ENTITY
    assert "event-title" in result.text
    assert database["bibliography"].count_documents({}) == 0


def test_internal_update_rejects_conflicting_event_names(
    client: testing.TestClient, bibliography: Bibliography, user: User
) -> None:
    stored_entry = BibliographyEntryFactory.build(event="Conference A")
    bibliography.create(stored_entry, user)

    result = post(
        client,
        f"/bibliography/{stored_entry['id']}",
        {**stored_entry, **CONFLICTING_EVENT_NAMES},
    )

    assert result.status == falcon.HTTP_UNPROCESSABLE_ENTITY
    assert bibliography.find(stored_entry["id"]) == stored_entry


def test_partner_create_rejects_conflicting_event_names(
    client: testing.TestClient, database: Database
) -> None:
    entry = BibliographyEntryFactory.build(**CONFLICTING_EVENT_NAMES)
    entry.pop("id")

    result = post(client, "/api/v1/bibliography", entry)

    assert result.status == falcon.HTTP_UNPROCESSABLE_ENTITY
    assert database["bibliography"].count_documents({}) == 0


def test_partner_update_rejects_conflicting_event_names(
    client: testing.TestClient, bibliography: Bibliography, user: User
) -> None:
    stored_entry = BibliographyEntryFactory.build(**{"event-title": "Conference B"})
    bibliography.create(stored_entry, user)

    result = post(
        client,
        f"/api/v1/bibliography/{stored_entry['id']}",
        {**stored_entry, **CONFLICTING_EVENT_NAMES},
    )

    assert result.status == falcon.HTTP_UNPROCESSABLE_ENTITY
    assert bibliography.find(stored_entry["id"]) == stored_entry


def test_matching_event_names_survive_an_editor_retitle(
    client: testing.TestClient, bibliography: Bibliography, user: User
) -> None:
    stored_entry = BibliographyEntryFactory.build(
        **{"event": "Conference B", "event-title": "Conference B"}
    )
    bibliography.create(stored_entry, user)

    result = post(
        client,
        f"/bibliography/{stored_entry['id']}",
        edit_in_editor(stored_entry, title="Retitled"),
    )

    assert result.status == falcon.HTTP_NO_CONTENT
    stored_after_edit = bibliography.find(stored_entry["id"])
    assert stored_after_edit["event-title"] == "Conference B"
    assert "event" not in stored_after_edit
