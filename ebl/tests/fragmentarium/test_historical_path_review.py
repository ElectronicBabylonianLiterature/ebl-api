from dataclasses import replace
from hashlib import sha256

import bson
import pytest

from ebl.errors import ConflictError, DataError
from ebl.fragmentarium.application.annotation_history import (
    HistoricalReview,
    PathCorrection,
)
from ebl.fragmentarium.application.annotation_target import HISTORICAL
from ebl.tests.fragmentarium.annotation_support import Editor, box, ku_lines


@pytest.fixture
def database(transactional_database):
    return transactional_database


def archive(
    editor: Editor, rows: list[dict], change: PathCorrection
) -> HistoricalReview:
    database = editor.database
    database["annotations"].insert_one({"fragmentNumber": "K.1", "annotations": rows})
    old = database["annotations"].find_one()
    original = database["media"].find_one()["representations"]["original"][
        "representation"
    ]
    return HistoricalReview(
        "archive-001",
        f"str:{editor.target.media_id}",
        original["checksum"],
        sha256(bson.encode(old)).hexdigest(),
        editor.text_revision,
        len(rows),
        "upright-percent-v1",
        path_corrections=(change,),
    )


def test_only_reviewed_duplicate_paths_can_be_rebound(context, database, user):
    editor = Editor(database, context, atf=ku_lines(3))
    rows = [box(), box("second", 40), box("third", 70, line=2)]
    change = PathCorrection("second", (0, 0, 0), (1, 0, 0), "ku", "KU")
    review = archive(editor, rows, change)
    before = editor.state()
    for corrections, error in (
        ((), DataError),
        ((change, change), DataError),
        ((replace(change, kind="invalid"),), DataError),
        ((replace(change, value="stale"),), ConflictError),
        ((replace(change, sign_name="unknown"),), DataError),
        ((replace(change, annotation_id="missing"),), ConflictError),
        ((replace(change, original_path=(1, 0, 0)),), ConflictError),
        ((PathCorrection("third", (2, 0, 0), (1, 0, 0), "ku", "KU"),), ConflictError),
        ((replace(change, reviewed_path=()),), DataError),
        ((replace(change, reviewed_path=change.original_path),), DataError),
        ((replace(change, reviewed_path=(2, 0, 0)),), DataError),
        ((replace(change, reviewed_path=(99, 0, 0)),), DataError),
    ):
        with pytest.raises(error):
            editor.service.bind_reviewed(
                editor.target, user, replace(review, path_corrections=corrections)
            )
    corrected = [rows[0], box("second", 40, line=1), rows[2]]
    invalid = editor.post(corrected, historicalReview={})
    assert invalid.status_code == 422
    assert "historicalReview" in invalid.json["description"]
    assert editor.state() == before

    conflict = editor.post(corrected)
    assert conflict.status_code == 409
    assert conflict.json["description"] == HISTORICAL
    assert editor.state() == before

    saved = editor.service.bind_reviewed(editor.target, user, review)
    actual = saved["annotations"]
    assert [row["data"] for row in actual] == [row["data"] for row in corrected]
    assert [row["geometry"] for row in actual] == [row["geometry"] for row in rows]
    assert actual[1]["croppedSign"]["label"] == "2"
    assert database["cropped_sign_images"].count_documents({}) == 3
    evidence = database["annotations"].find_one()["historicalReview"]
    assert evidence["document_sha256"] == review.document_sha256
    assert evidence["path_corrections"] == [
        {
            "annotation_id": "second",
            "original_path": [0, 0, 0],
            "reviewed_path": [1, 0, 0],
            "kind": "HasSign",
            "sign_name": "KU",
            "value": "ku",
        }
    ]
    assert database["changelog"].find_one()["resource_id"] == editor.target.key
    with pytest.raises(ConflictError):
        editor.service.bind_reviewed(editor.target, user, review)
    assert editor.post(rows, version=1).status_code == 422


def test_correcting_a_duplicate_can_restore_a_different_reading(
    context, database, user
):
    editor = Editor(database, context, atf="1. ku-nu")
    database["signs"].insert_one(
        {"_id": "NU", "lists": [], "values": [{"value": "nu", "subIndex": 1}]}
    )
    change = PathCorrection("second", (0, 0, 0), (0, 0, 2), "nu", "NU")
    review = archive(editor, [box(), box("second", 40)], change)
    saved = editor.service.bind_reviewed(editor.target, user, review)
    assert saved["annotations"][1]["data"] == {
        "id": "second",
        "type": "HasSign",
        "value": "nu",
        "signName": "NU",
        "path": [0, 0, 2],
    }
