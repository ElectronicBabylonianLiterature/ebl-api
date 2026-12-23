from dataclasses import replace
from unittest.mock import patch

import attr
import pytest
from falcon import testing
from falcon_auth import NoneAuthBackend

from ebl.app import create_app
from ebl.ebl_ai_client import EblAiClient
from ebl.fragmentarium.domain.annotation import Annotations
from ebl.tests.fragmentarium.annotation_support import Editor, box, disable_legacy, seed
from ebl.tests.media.factories import SECOND_PHOTO_MEDIA_ID
from ebl.users.domain.user import Guest


@pytest.fixture
def database(transactional_database):
    return transactional_database


@pytest.mark.parametrize("stage", ["save", "generate", "detector"])
def test_capacity_errors_are_retryable_without_writes(context, database, stage):
    editor = Editor(database, context)
    before = editor.state()
    module = (
        "ebl.ebl_ai_client"
        if stage == "detector"
        else "ebl.fragmentarium.application.annotation_images"
    )
    with patch(module + "._SLOTS") as slots:
        slots.acquire.return_value = False
        response = (
            editor.post([box()]) if stage == "save" else editor.get(generate=True)
        )
    assert response.status_code == 503
    assert response.headers["retry-after"] == "2"
    assert "busy" in response.json["description"]
    assert editor.state() == before


def test_media_only_end_to_end(context, database, monkeypatch, user):
    disable_legacy(context, monkeypatch)
    editor = Editor(database, context)
    assert editor.client.simulate_get("/fragments/K.1/photo").status_code == 404
    assert editor.client.simulate_get("/fragments/K.1").status_code == 200
    before = list(database["media.chunks"].find())
    assert editor.get().json["annotationRevision"] == 0

    def infer(self, number, image):
        assert image.startswith(b"\x89PNG")
        return Annotations(number)

    monkeypatch.setattr(EblAiClient, "generate_annotations", infer)
    assert editor.get(generate=True).status_code == 200
    saved = editor.post([box()])
    assert saved.status_code == 200
    assert saved.headers["cache-control"] == "private, no-store"
    assert saved.json["annotations"][0]["croppedSign"]["label"] == "1"
    assert editor.get().json == saved.json
    assert len(editor.sign_images("KU")) == 1
    editor.service.regenerate(editor.target, user, 1)
    assert editor.post([], 2).json["annotationRevision"] == 3
    assert editor.get().json["annotations"] == []
    assert database["cropped_sign_images"].count_documents({}) == 0
    assert list(database["media.chunks"].find()) == before


def test_no_implicit_selection_or_legacy_route(context, database, client, guest_client):
    editor = Editor(database, context)
    assert client.simulate_get(editor.url).status_code == 503
    assert client.simulate_post(editor.url, json={}).status_code == 503
    assert guest_client.simulate_get(editor.url).status_code == 403
    assert editor.client.simulate_get(editor.url).status_code == 400
    assert (
        editor.client.simulate_post(editor.url, json={"annotations": []}).status_code
        == 400
    )
    assert editor.post([], fragmentNumber="K.2").status_code == 422
    assert editor.get(replace(editor.target, revision="stale")).status_code == 409
    assert (
        editor.post([], target=replace(editor.target, revision="stale")).status_code
        == 409
    )
    assert editor.post([], mediaId=SECOND_PHOTO_MEDIA_ID).status_code == 404
    assert editor.post([], mediaId={"$ne": None}).status_code == 422
    guest = testing.TestClient(
        create_app(attr.evolve(editor.context, auth_backend=NoneAuthBackend(Guest)))
    )
    assert guest.simulate_post(editor.url, json={}).status_code == 403


def test_independent_equal_dimension_photos_and_primary_changes(context, database):
    editor = Editor(database, context)
    second = seed(
        editor.repository, editor.runtime, editor.number, SECOND_PHOTO_MEDIA_ID, "blue"
    )
    saved = editor.post([box()])
    assert saved.status_code == 200
    editor.repository.set_primary(editor.number, second.media_id)
    assert editor.get(second).json["annotations"] == []
    assert editor.post([box(x=50)], target=second).status_code == 200
    assert editor.get().json == saved.json
    assert editor.post([], 1, target=second).status_code == 200
    assert editor.get().json == saved.json
    assert database["cropped_sign_images"].count_documents({}) == 1


def test_vat_269_181_unbound_boxes_never_reassigned(context, database, monkeypatch):
    disable_legacy(context, monkeypatch)
    editor = Editor(database, context, "VAT.269")
    database["annotations"].insert_one(
        {"fragmentNumber": "VAT.269", "annotations": [box(str(i)) for i in range(181)]}
    )
    before = editor.state()
    for result in (editor.get(), editor.get(generate=True), editor.post([])):
        assert result.status_code == 409
        assert "curator" in result.json["description"]
    assert editor.sign_images("KU") == []
    assert editor.state() == before


@pytest.mark.parametrize(
    "collection,scope,status",
    [
        ("fragments", "read:COPENHAGEN-fragments", 403),
        ("media", "read:ARNAUD-media", 404),
    ],
)
def test_access_required_on_every_operation(
    context, database, collection, scope, status
):
    editor = Editor(database, context)
    assert editor.post([box()]).status_code == 200
    database[collection].update_one({}, {"$set": {"authorizedScopes": [scope]}})
    before = editor.state()
    for result in (editor.get(), editor.get(generate=True), editor.post([], 1)):
        assert result.status_code == status
    assert editor.sign_images("KU") == []
    assert editor.state() == before


@pytest.mark.parametrize("role", ["original", "display"])
def test_borrowed_handles_rejected_before_open(context, database, monkeypatch, role):
    editor = Editor(database, context)
    handle = database["media"].find_one()["representations"][role]
    database["mediaFiles"].update_one(
        {"_id": handle["value"]},
        {"$set": {"ownership": "borrowed", "bucket": "photos"}},
    )

    def fail(*args):
        raise AssertionError("Unexpected open")

    monkeypatch.setattr(editor.runtime.store, "open_representation", fail)
    assert editor.get().status_code == 409
    assert editor.post([box()]).status_code == 409


def test_edition_change_preserves_set_for_review(context, database, monkeypatch):
    disable_legacy(context, monkeypatch)
    editor = Editor(database, context)
    assert editor.post([box()]).status_code == 200
    before = editor.state()[:2]
    edited = editor.client.simulate_post(
        "/fragments/K.1/edition", json={"transliteration": "$ single ruling"}
    )
    assert edited.status_code == 200
    assert editor.get().status_code == 409
    assert editor.post([], 1).status_code == 409
    assert editor.state()[:2] == before


def test_standalone_boxes_survive_edition_changes_outside_sign_search(
    context, database
):
    editor = Editor(database, context)
    entries = []
    for kind, value in (("UnclearSign", "x"), ("Predicted", ""), ("Blank", "")):
        entry = box(kind)
        entry["data"].update(type=kind, value=value, path=[])
        entries.append(entry)
    saved = editor.post(entries)
    assert saved.status_code == 200
    assert not list(editor.context.annotations_repository.find_by_sign("KU"))
    assert editor.sign_images("KU") == []
    edited = editor.client.simulate_post(
        "/fragments/K.1/edition", json={"transliteration": "$ single ruling"}
    )
    assert edited.status_code == 200
    assert editor.get().json["annotations"] == saved.json["annotations"]


def test_corrupt_source_fails_without_losing_crops(context, database):
    editor = Editor(database, context)
    assert editor.post([box()]).status_code == 200
    handle = database["media"].find_one()["representations"]["original"]
    file_id = database["mediaFiles"].find_one({"_id": handle["value"]})["fileId"]
    database["media.chunks"].update_one(
        {"files_id": file_id}, {"$set": {"data": b"broken"}}
    )
    before = editor.state()
    result = editor.post([box(x=50)], 1)
    assert result.status_code in (409, 422)
    assert result.json["description"]
    assert editor.state() == before


def test_sign_name_must_match_reading_and_sub_index(context, database):
    editor = Editor(database, context)
    database["signs"].insert_one(
        {"_id": "SECOND", "values": [{"value": "ku", "subIndex": 2}]}
    )
    annotation = box()
    annotation["data"]["signName"] = "SECOND"
    assert editor.post([annotation]).status_code == 422
    assert not database["annotations"].find_one()
    database["signs"].update_one(
        {"_id": "SECOND"}, {"$push": {"values": {"value": "ku", "subIndex": 1}}}
    )
    assert editor.post([annotation]).status_code == 200
    assert len(editor.sign_images("SECOND")) == 1


def test_sign_images_require_all_photo_bindings_to_be_resolved(context, database):
    editor = Editor(database, context)
    assert not editor.context.annotations_repository.visible_signs(
        [], Guest(), editor.runtime
    )
    assert editor.post([box()]).status_code == 200
    assert len(editor.sign_images("KU")) == 1
    annotations = database["annotations"]
    unresolved = annotations.insert_one({"fragmentNumber": "K.1", "annotations": []})
    assert editor.sign_images("KU") == []
    annotations.update_one(
        {"_id": unresolved.inserted_id}, {"$set": {"mediaId": SECOND_PHOTO_MEDIA_ID}}
    )
    assert editor.sign_images("KU") == []
