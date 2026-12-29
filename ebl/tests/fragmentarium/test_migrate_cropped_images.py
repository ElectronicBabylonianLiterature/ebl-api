from dataclasses import replace
from hashlib import sha256

import bson
import pytest
from falcon import testing

from ebl.errors import ConflictError, DataError
from ebl.fragmentarium import migrate_cropped_images as module
from ebl.fragmentarium.application.annotation_history import (
    HistoricalReview,
    TextReview,
)
from ebl.fragmentarium.application.annotation_images import AnnotationImages
from ebl.tests.fragmentarium.annotation_support import Editor, box, ku_lines


@pytest.fixture
def database(transactional_database):
    return transactional_database


def test_bulk_cleanup_is_disabled():
    with pytest.raises(SystemExit, match="disabled"):
        module.main()


def test_regeneration_requires_exact_set_and_binding(context, database, user):
    editor = Editor(database, context)
    old = editor.post([box()]).json
    with pytest.raises(ConflictError):
        module.regenerate_images(editor.context, user, editor.target, 0)
    saved = module.regenerate_images(editor.context, user, editor.target, 1)
    assert saved["annotationRevision"] == 2
    assert (
        saved["annotations"][0]["croppedSign"] != old["annotations"][0]["croppedSign"]
    )


def test_audited_historical_review_requires_trusted_evidence_and_cas(
    context, database, user, monkeypatch
):
    editor = Editor(database, context)
    row = {**box(), "croppedSign": {"imageId": "old", "label": "old"}}
    database["annotations"].insert_one(
        {"fragmentNumber": "K.1", "annotations": [row], "provenance": "site"}
    )
    database["cropped_sign_images"].insert_one({"_id": "old", "image": "historical"})
    old = database["annotations"].find_one()
    original = database["media"].find_one()["representations"]["original"][
        "representation"
    ]
    review = HistoricalReview(
        "archive-001",
        f"str:{editor.target.media_id}",
        original["checksum"],
        sha256(bson.encode(old)).hexdigest(),
        editor.text_revision,
        1,
        "upright-percent-v1",
    )
    for bad in (
        replace(review, reviewed_boxes=0),
        replace(review, original_sha256="b" * 64),
        replace(review, document_sha256="a" * 64),
        replace(review, file_id="str:other"),
        replace(review, frame="raw"),
        replace(review, text_sha256="stale"),
    ):
        with pytest.raises(ConflictError):
            editor.service.bind_reviewed(editor.target, user, bad)
    with monkeypatch.context() as patch:

        def change(*args):
            database["annotations"].update_one({}, {"$set": {"provenance": "race"}})
            return ["staged"]

        patch.setattr(AnnotationImages, "crops", change)
        with pytest.raises(ConflictError):
            editor.service.bind_reviewed(editor.target, user, review)
    assert not database["changelog"].find_one()
    database["annotations"].update_one({}, {"$set": {"provenance": "site"}})
    result = editor.service.bind_reviewed(editor.target, user, review)
    assert result["annotationRevision"] == 1
    assert result["provenance"] == "site"
    assert result["annotations"][0]["croppedSign"]["imageId"] != "old"
    assert (
        database["annotations"].find_one()["historicalReview"]["archive_reference"]
        == "archive-001"
    )
    assert database["cropped_sign_images"].find_one({"_id": "old"})
    assert database["changelog"].find_one()["resource_id"] == editor.target.key
    assert editor.get().json == result
    with pytest.raises(ConflictError):
        editor.service.bind_reviewed(editor.target, user, review)


def test_empty_historical_set_requires_attestation(context, database, user):
    editor = Editor(database, context)
    database["annotations"].insert_one({"fragmentNumber": "K.1", "annotations": []})
    assert editor.get().status_code == 409
    old = database["annotations"].find_one()
    media = database["media"].find_one()
    review = HistoricalReview(
        "archive-empty",
        f"str:{editor.target.media_id}",
        media["representations"]["original"]["representation"]["checksum"],
        sha256(bson.encode(old)).hexdigest(),
        editor.text_revision,
        0,
        "upright-percent-v1",
    )
    with pytest.raises(ConflictError):
        editor.service.bind_reviewed(
            editor.target, user, replace(review, archive_reference="")
        )
    database["media"].update_one({}, {"$set": {"importSource.container": "other"}})
    with pytest.raises(ConflictError):
        editor.service.bind_reviewed(editor.target, user, review)
    database["media"].update_one({}, {"$set": {"importSource.container": "photos"}})
    editor.service.bind_reviewed(editor.target, user, review)
    assert editor.post([box()], 1).status_code == 200


def test_review_stale_paths_keeps_crops_and_records_new_digest(context, database, user):
    editor = Editor(database, context)
    original = editor.post([box()]).json
    before = original["annotations"][0]["croppedSign"]["imageId"]
    edited = editor.client.simulate_post(
        "/fragments/K.1/edition", json={"transliteration": "@obverse\n1. ku"}
    )
    assert edited.status_code == 200
    assert editor.get().status_code == 409
    response = editor.client.simulate_get("/fragments/K.1")
    assert isinstance(response, testing.Result)
    fragment = response.json
    assert isinstance(fragment, dict)
    current = fragment["textRevision"]
    review = TextReview("edition-2", 1, editor.text_revision, current)
    restore = editor.service.review_edition
    with pytest.raises(ConflictError):
        restore(editor.target, user, replace(review, archive_reference=""), [box()])
    with pytest.raises(ConflictError):
        restore(
            editor.target, user, replace(review, reviewed_text_sha256="stale"), [box()]
        )
    with pytest.raises(ConflictError):
        restore(editor.target, user, replace(review, annotation_revision=2), [box()])
    with pytest.raises(DataError):
        restore(editor.target, user, review, [box()])
    moved = box()
    moved["data"]["path"][0] = 1
    result = restore(editor.target, user, review, [moved])
    assert result["annotationRevision"] == 2
    assert result["textRevision"] == current
    assert result["annotations"][0]["croppedSign"]["imageId"] == before
    assert editor.get().json == result
    assert (
        database["annotations"].find_one()["textReview"]["archive_reference"]
        == "edition-2"
    )
    with pytest.raises(ConflictError):
        restore(editor.target, user, review, [moved])


def test_regenerate_splits_large_sets_and_publishes_once(
    context, database, user, monkeypatch
):
    from ebl.fragmentarium.application.annotation_pixels import CropBatchLimit

    editor = Editor(database, context, atf=ku_lines(40))
    entries = [box(str(index), line=index) for index in range(40)]
    batches = []

    def crops(self, stored, changed):
        batches.append(len(changed))
        if len(changed) > 32:
            raise CropBatchLimit("pixel budget")
        return [entry.data.id for entry in changed]

    monkeypatch.setattr(AnnotationImages, "crops", crops)
    assert editor.post(entries[:20]).status_code == 200
    assert editor.post(entries, 1).status_code == 200
    before = editor.state()

    def failed_batch(self, stored, changed):
        if changed[0].data.id == "20":
            raise ValueError("invalid tile")
        return crops(self, stored, changed)

    with monkeypatch.context() as patch:
        patch.setattr(AnnotationImages, "crops", failed_batch)
        with pytest.raises(DataError):
            editor.service.regenerate(editor.target, user, 2)
    assert editor.state() == before
    batches.clear()
    result = editor.service.regenerate(editor.target, user, 2)
    assert batches == [40, 20, 20]
    assert result["annotationRevision"] == 3
    assert database["changelog"].count_documents({}) == 3
    assert database["cropped_sign_images"].count_documents({}) == 40
    for row in result["annotations"]:
        image_id = row["croppedSign"]["imageId"]
        assert (
            database["cropped_sign_images"].find_one({"_id": image_id})["image"]
            == row["data"]["id"]
        )


def test_interactive_save_splits_encoded_output_only(context, database, monkeypatch):
    from ebl.fragmentarium.application.annotation_pixels import (
        CropBatchLimit,
        CropOutputLimit,
    )

    editor = Editor(database, context, atf=ku_lines(8))
    entries = [box(str(index), line=index) for index in range(8)]
    batches = []
    limit = CropBatchLimit
    capacity = 2

    def crops(self, stored, changed):
        batches.append(len(changed))
        if len(changed) > capacity:
            raise limit("too large")
        return [entry.data.id for entry in changed]

    monkeypatch.setattr(AnnotationImages, "crops", crops)
    before = editor.state()
    assert editor.post(entries).status_code != 200
    assert batches == [8]
    assert editor.state() == before
    batches.clear()
    limit = CropOutputLimit
    capacity = 1
    assert editor.post(entries).status_code != 200
    assert batches == [8, 4, 2]
    assert editor.state() == before
    batches.clear()
    capacity = 2
    assert editor.post(entries).status_code == 200
    assert batches == [8, 4, 2, 2, 4, 2, 2]
    assert database["changelog"].count_documents({}) == 1
    assert database["cropped_sign_images"].count_documents({}) == 8
