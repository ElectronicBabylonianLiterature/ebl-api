from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from ebl.changelog import Changelog
from ebl.errors import ConflictError
from ebl.fragmentarium.application.annotation_images import AnnotationImages
from ebl.tests.fragmentarium.annotation_support import Editor, box


@pytest.fixture
def database(transactional_database):
    return transactional_database


@pytest.fixture
def editor(database, context):
    return Editor(database, context)


def test_reuse_and_metadata(editor, database, monkeypatch):
    saved = editor.post([box()]).json
    original = saved["annotations"][0]["croppedSign"]
    classification = {
        "clusterId": "A",
        "isCentroid": True,
        "clusterSize": 1,
        "isMain": True,
        "form": "main",
        "clusterRank": 0,
    }
    database["annotations"].update_one(
        {},
        {
            "$set": {
                "annotations.0.pcaClustering": classification,
                "annotations.0.provenance": "reviewer",
                "provenance": "site",
            }
        },
    )
    with monkeypatch.context() as patch:

        def fail(*args):
            raise AssertionError("Unchanged boxes must reuse crops.")

        patch.setattr(AnnotationImages, "crops", fail)
        response = editor.post(
            [{**box(), "croppedSign": {"imageId": "forged"}}], 1, provenance="fake"
        ).json
        row = response["annotations"][0]
        assert row["croppedSign"] == original
        assert row["pcaClustering"] == classification
        assert row["provenance"] == "reviewer"
        assert response["provenance"] == "site"
    assert (
        editor.client.simulate_get("/signs/KU/images").json[0]["provenance"] == "site"
    )
    edited = editor.post([box(x=30)], 2).json["annotations"][0]
    assert "pcaClustering" not in edited
    assert edited["croppedSign"] != original
    assert database["cropped_sign_images"].count_documents({}) == 1


@pytest.mark.parametrize(
    "path",
    [
        [],
        [-1],
        [1],
        [0, 0],
        [0, 0, 1],
        [0, 0, -1],
        [0, 0, 0, 0],
        [0, 0, 99],
        [0, False, 0],
        [0, 0, 0.1],
    ],
)
def test_invalid_paths_fail_before_mutation(editor, path):
    entry = box()
    entry["data"]["path"] = path
    assert editor.post([entry]).status_code == 422


@pytest.mark.parametrize(
    "field,value", [("width", 0), ("height", -1), ("x", 92), ("y", "2")]
)
def test_invalid_geometry_and_duplicates(editor, field, value):
    entry = box()
    entry["geometry"][field] = value
    assert editor.post([entry]).status_code == 422
    assert editor.post([box(), box()]).status_code == 422


@pytest.mark.parametrize("stage", ["crop", "log"])
def test_failure_retains_all_committed_state(editor, monkeypatch, stage):
    assert editor.post([box()]).status_code == 200
    before = editor.state()

    def fail(*args, **kwargs):
        raise RuntimeError("Injected failure")

    if stage == "crop":
        monkeypatch.setattr(AnnotationImages, "crops", fail)
    else:
        monkeypatch.setattr(Changelog, "create", fail)
    assert editor.post([box(x=30)], 1).status_code == 500
    assert editor.state() == before


def test_stale_writes_and_stale_text(editor, database):
    assert editor.post([box()]).status_code == 200
    assert editor.post([], 0).status_code == 409
    database["fragments"].update_one({}, {"$set": {"text.lines": []}})
    before = editor.state()
    assert editor.post([], 1).status_code == 409
    assert editor.get().status_code == 409
    assert editor.client.simulate_get("/signs/KU/images").json == []
    assert editor.state() == before


@pytest.mark.parametrize("collection", ["media", "fragments"])
def test_concurrent_revocation_aborts_publication(
    editor, database, monkeypatch, collection
):
    def revoke(*args):
        database[collection].update_one(
            {}, {"$set": {"authorizedScopes": ["read:COPENHAGEN-fragments"]}}
        )
        return ["staged"]

    monkeypatch.setattr(AnnotationImages, "crops", revoke)
    assert editor.post([box()]).status_code == 409
    assert not database["annotations"].find_one()
    assert not database["cropped_sign_images"].find_one()
    assert not database["changelog"].find_one()


def test_simultaneous_first_write_has_one_winner(editor, database, monkeypatch, user):
    barrier = Barrier(2)

    def stage(*args):
        barrier.wait(timeout=10)
        return ["staged"]

    monkeypatch.setattr(AnnotationImages, "crops", stage)

    def save(x):
        try:
            return editor.service.update(
                editor.target, user, 0, [box(x=x)], editor.text_revision
            )["annotationRevision"]
        except ConflictError:
            return 0

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(save, (20, 30))) == [0, 1]
    for name in ("annotations", "cropped_sign_images", "changelog"):
        assert database[name].count_documents({}) == 1


def test_first_save_rejects_changed_text_even_at_same_sign(editor, database):
    from ebl.transliteration.application.text_schema import TextSchema
    from ebl.transliteration.domain.atf_parsers.lark_parser import parse_atf_lark

    initial = editor.get().json
    assert (
        initial["textRevision"]
        == editor.client.simulate_get("/fragments/K.1").json["textRevision"]
    )
    database["fragments"].update_one(
        {}, {"$set": {"text": TextSchema().dump(parse_atf_lark("1. ku-na"))}}
    )
    assert editor.post([box()]).status_code == 409
    assert editor.get().json["textRevision"] != initial["textRevision"]
    assert not database["annotations"].find_one()


def test_uncertain_commit_does_not_remove_published_data(editor, database, monkeypatch):
    from pymongo.errors import OperationFailure

    from ebl.fragmentarium.infrastructure import (
        mongo_annotation_publication as publication,
    )

    run = publication.run_in_transaction

    def lost_ack(client, operation):
        run(client, operation)
        raise OperationFailure(
            "lost commit response",
            details={"errorLabels": ["UnknownTransactionCommitResult"]},
        )

    monkeypatch.setattr(publication, "run_in_transaction", lost_ack)
    response = editor.post([box()])
    assert response.status_code == 409
    assert "unknown" in response.json["description"]
    assert editor.get().json["annotationRevision"] == 1
    assert editor.post([], 0).status_code == 409
    assert database["cropped_sign_images"].count_documents({}) == 1
    assert database["changelog"].count_documents({}) == 1


def test_binding_and_photo_deletion_serialize(editor, database, monkeypatch):
    def delete_before_commit(*args):
        editor.repository.delete(editor.target.media_id)
        return ["staged"]

    monkeypatch.setattr(AnnotationImages, "crops", delete_before_commit)
    assert editor.post([box()]).status_code == 409
    assert not database["annotations"].find_one()
    assert not database["cropped_sign_images"].find_one()


def test_bound_photo_cannot_be_deleted(editor):
    assert editor.post([box()]).status_code == 200
    with pytest.raises(ConflictError):
        editor.repository.delete(editor.target.media_id)
    assert editor.get().json["annotationRevision"] == 1


def test_generation_discarded_on_revocation(editor, database, monkeypatch):
    from ebl.fragmentarium.domain.annotation import Annotations

    def revoke(*args):
        database["media"].update_one(
            {}, {"$set": {"authorizedScopes": ["read:ARNAUD-media"]}}
        )
        return Annotations(editor.number)

    monkeypatch.setattr(AnnotationImages, "generate", revoke)
    assert editor.get(generate=True).status_code == 404
