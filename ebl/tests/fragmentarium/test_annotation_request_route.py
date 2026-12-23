import pytest
from falcon import testing
from pymongo.database import Database

from ebl.context import Context
from ebl.fragmentarium.application.annotation_pixels import MAX_BOXES
from ebl.tests.fragmentarium.annotation_support import Editor, box


@pytest.fixture
def database(transactional_database: Database) -> Database:
    return transactional_database


@pytest.fixture
def editor(database: Database, context: Context) -> Editor:
    return Editor(database, context)


def test_unknown_annotation_fields_reject_the_entire_save(editor: Editor) -> None:
    before = editor.state()
    extra = box("second")
    extra["data"].update(type="Blank", path=[], value="")
    extra["selection"] = {"mode": "EDITING"}

    envelope = editor.post([box()], textRevison=editor.text_revision)
    row = editor.post([box(), extra])

    assert envelope.status_code == row.status_code == 422
    assert "textRevison" in envelope.json["description"]
    assert "selection" in row.json["description"]
    assert editor.state() == before


def test_read_only_fields_cannot_replace_saved_metadata(editor: Editor) -> None:
    saved = editor.post([box()]).json
    original = saved["annotations"][0]
    forged = {
        **original,
        "croppedSign": {"imageId": "forged"},
        "pcaClustering": {"clusterId": "forged"},
        "provenance": "forged",
    }

    result = editor.post([forged], 1, provenance="forged")

    assert result.status_code == 200
    assert result.json["annotations"] == [original]
    assert "provenance" not in result.json


def test_annotation_request_limits_rows_before_loading_them(editor: Editor) -> None:
    response = editor.post([{}] * (MAX_BOXES + 1))

    assert response.status_code == 422
    assert str(MAX_BOXES) in response.json["description"]


def test_annotation_revision_is_never_coerced_to_zero(editor: Editor) -> None:
    assert editor.post([], annotationRevision=False).status_code == 409
    assert editor.post([], annotationRevision="0").status_code == 409
    assert editor.get().json["annotationRevision"] == 0


def test_generate_annotations_requires_a_boolean_string(editor: Editor) -> None:
    response = editor.client.simulate_get(
        editor.url,
        params={
            "mediaId": str(editor.target.media_id),
            "revision": editor.target.revision,
            "generateAnnotations": "yes",
        },
    )

    assert isinstance(response, testing.Result)
    assert response.status_code == 422
    payload = response.json
    assert isinstance(payload, dict)
    assert payload["description"] == "generateAnnotations must be true or false."
