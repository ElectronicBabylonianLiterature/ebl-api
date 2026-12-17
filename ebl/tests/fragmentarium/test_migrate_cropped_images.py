from dataclasses import replace
from hashlib import sha256

import bson
import pytest

from ebl.errors import ConflictError
from ebl.fragmentarium import migrate_cropped_images as module
from ebl.fragmentarium.application.annotation_history import HistoricalReview
from ebl.fragmentarium.application.annotation_images import AnnotationImages
from ebl.tests.fragmentarium.annotation_support import Editor, box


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
