"""Create, retitle in the editor, read: an edit never changes what it did not touch."""

from typing import cast

import falcon
from falcon import testing

from ebl.bibliography.application.bibliography import Bibliography
from ebl.tests.bibliography.citation_js_editor_model import edit_in_editor
from ebl.tests.factories.bibliography import BibliographyEntryFactory
from ebl.users.domain.user import User

RETITLED = "Retitled in the editor"


def save_edit(client: testing.TestClient, entry: dict) -> testing.Result:
    return cast(
        testing.Result, client.simulate_post(f"/bibliography/{entry['id']}", json=entry)
    )


def test_a_retitle_keeps_every_csl_1_0_2_field(
    client: testing.TestClient, bibliography: Bibliography, user: User
) -> None:
    stored_entry = BibliographyEntryFactory.build(
        **{
            "citation-key": "aaboe1955onthebabyl",
            "part-number": "2",
            "part-title": "Texts",
            "printing": "3",
            "available-date": {"date-parts": [[1955]]},
            "chair": [{"family": "Aaboe"}],
            "custom": {"S2ID": "c7c4c7b6f5"},
        }
    )
    bibliography.create(stored_entry, user)

    result = save_edit(client, edit_in_editor(stored_entry, title=RETITLED))

    assert result.status == falcon.HTTP_NO_CONTENT
    assert bibliography.find(stored_entry["id"]) == {**stored_entry, "title": RETITLED}


def test_a_retitle_cannot_turn_a_versioned_book_into_software(
    client: testing.TestClient, bibliography: Bibliography, user: User
) -> None:
    stored_entry = BibliographyEntryFactory.build(type="book", version="2nd")
    bibliography.create(stored_entry, user)
    edited_entry = edit_in_editor(stored_entry, title=RETITLED)

    result = save_edit(client, edited_entry)

    assert edited_entry["type"] == "software"
    assert result.status == falcon.HTTP_BAD_REQUEST
    assert bibliography.find(stored_entry["id"]) == stored_entry


def test_a_retitle_stores_event_under_its_csl_1_0_2_name(
    client: testing.TestClient, bibliography: Bibliography, user: User
) -> None:
    stored_entry = BibliographyEntryFactory.build(event="RAI 60")
    bibliography.create(stored_entry, user)

    result = save_edit(client, edit_in_editor(stored_entry, title=RETITLED))

    expected_entry = {**stored_entry, "title": RETITLED, "event-title": "RAI 60"}
    expected_entry.pop("event")
    assert result.status == falcon.HTTP_NO_CONTENT
    assert bibliography.find(stored_entry["id"]) == expected_entry
