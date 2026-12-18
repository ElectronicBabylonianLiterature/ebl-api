import json
from pathlib import Path
from typing import Optional, cast

import pytest
from pymongo.database import Database
from pymongo.errors import OperationFailure

from ebl.io.media.import_manifest import main
from ebl.media.application.media_stored import StoredMedia
from ebl.media.domain import MediaId, MediaImportSource
from ebl.media.infrastructure.grid_fs_media_representation_store import (
    HANDLE_COLLECTION,
    GridFsMediaRepresentationStore,
)
from ebl.media.infrastructure.manifest_parsing import media_id_for
from ebl.media.infrastructure.media_documents import source_key
from ebl.media.infrastructure.mongo_media_repository import MongoMediaRepository
from ebl.media.infrastructure.mongo_media_sources import SOURCE_COLLECTION
from ebl.tests.media.manifest_cli_helpers import (
    BorrowedClient,
    arguments,
    captured,
    report_lines,
    seed,
    write_manifest,
)

CONFIRM = ("--confirm-database", "ebldev")
MEDIA_ID = media_id_for("test", "p23/Msk.7222")


@pytest.fixture(autouse=True)
def uri(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TEST_MONGODB_URI", "mongodb://unused")


def run(database: Database, command: list[str]) -> int:
    return main(command, lambda _: BorrowedClient(database))


def live_handles(database: Database) -> set[str]:
    return {
        record["_id"]
        for record in database[HANDLE_COLLECTION].find(
            {"handle.mediaId": str(MEDIA_ID), "deleted": False}
        )
    }


def test_an_ambiguous_commit_keeps_representations_of_a_later_visible_record(
    tmp_path: Path,
    media_database: Database,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed(media_database)
    create = MongoMediaRepository.create
    find_stored_by_id = MongoMediaRepository.find_stored_by_id
    lookups_before_visible: list[int] = []

    def commit_then_lose_outcome(
        self: MongoMediaRepository, media: StoredMedia
    ) -> MediaId:
        create(self, media)
        lookups_before_visible.append(1)
        raise OperationFailure(
            "commit outcome unknown",
            details={"errorLabels": ["UnknownTransactionCommitResult"]},
        )

    def not_yet_visible(
        self: MongoMediaRepository, media_id: MediaId
    ) -> Optional[StoredMedia]:
        if lookups_before_visible:
            lookups_before_visible.pop()
            return None
        return find_stored_by_id(self, media_id)

    monkeypatch.setattr(MongoMediaRepository, "create", commit_then_lose_outcome)
    monkeypatch.setattr(MongoMediaRepository, "find_stored_by_id", not_yet_visible)
    manifest = write_manifest(tmp_path)
    assert run(media_database, arguments("apply", tmp_path, manifest, *CONFIRM)) == 1
    assert "transaction outcome is unknown" in captured(capsys)[1]
    [line] = report_lines(str(next(tmp_path.glob("manifest.apply.*.report.jsonl"))))
    assert line["outcome"] == "uncertain"
    assert set(cast(list[str], line["handles"])) == live_handles(media_database)
    assert len(live_handles(media_database)) == 5

    monkeypatch.undo()
    monkeypatch.setenv("TEST_MONGODB_URI", "mongodb://unused")
    stored = MongoMediaRepository(media_database).find_stored_by_id(MEDIA_ID)
    assert stored is not None
    store = GridFsMediaRepresentationStore(media_database)
    for handle in stored.representations.handles:
        with store.open_representation(handle).content as content:
            assert content.read()
    capsys.readouterr()
    assert run(media_database, arguments("reconcile", tmp_path, manifest)) == 0
    assert json.loads(captured(capsys)[0])["counts"] == {"orphaned": 0}


def test_a_dangling_source_reservation_is_recorded_in_the_report(
    tmp_path: Path, media_database: Database, capsys: pytest.CaptureFixture[str]
) -> None:
    seed(media_database)
    media_database[SOURCE_COLLECTION].insert_one(
        {
            "_id": source_key(MediaImportSource("test", "p99/Msk.7299")),
            "mediaId": "missing-media",
        }
    )
    manifest = write_manifest(tmp_path)
    assert run(media_database, arguments("apply", tmp_path, manifest, *CONFIRM)) == 1
    assert "reconciliation before index setup" in captured(capsys)[1]
    report = next(tmp_path.glob("manifest.apply.*.report.jsonl"))
    [line] = report_lines(str(report))
    assert line["stage"] == "initialization"
    assert line["outcome"] == "blocked"
    assert "reconciliation before index setup" in str(line["reason"])
    assert live_handles(media_database) == set()
