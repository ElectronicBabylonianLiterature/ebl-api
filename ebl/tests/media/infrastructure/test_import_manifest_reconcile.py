import io
import json
from pathlib import Path
from typing import Optional, Sequence, cast

import pytest
from pymongo import ReadPreference
from pymongo.database import Database
from pymongo.errors import AutoReconnect

from ebl.io.media import import_manifest
from ebl.io.media.import_manifest import main
from ebl.media.application.media_stored import (
    OriginalRepresentationWriteRequest,
    StoredMedia,
)
from ebl.media.domain import MediaId
from ebl.media.infrastructure.grid_fs_media_representation_store import (
    HANDLE_COLLECTION,
    GridFsMediaRepresentationStore,
)
from ebl.media.infrastructure.manifest_images import inspect_original
from ebl.media.infrastructure.manifest_parsing import Manifest, media_id_for
from ebl.media.infrastructure.manifest_reconcile import OrphanedRepresentations
from ebl.media.infrastructure.media_binary_validation import DEFAULT_MAX_FILE_SIZE
from ebl.media.infrastructure.mongo_media_repository import MongoMediaRepository
from ebl.tests.media.manifest_cli_helpers import (
    ITEM,
    SECOND,
    BorrowedClient,
    arguments,
    captured,
    report_lines,
    seed,
    write_manifest,
)

CONFIRM = ("--confirm-database", "ebldev")
UNRESTRICTED = "--allow-unrestricted"


@pytest.fixture(autouse=True)
def uri(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TEST_MONGODB_URI", "mongodb://unused")


def run(database: Database, command: list[str]) -> int:
    return main(command, lambda _: BorrowedClient(database))


def result(capsys: pytest.CaptureFixture[str]) -> dict[str, object]:
    return json.loads(captured(capsys)[0])


def orphan_for(database: Database, file_id: str, image: Path) -> str:
    content = image.read_bytes()
    return (
        GridFsMediaRepresentationStore(database)
        .write_original(
            OriginalRepresentationWriteRequest(
                media_id_for("test", file_id),
                io.BytesIO(content),
                inspect_original(content, DEFAULT_MAX_FILE_SIZE),
            )
        )
        .value
    )


def assert_committed_media_opens(database: Database, file_id: str) -> None:
    stored = MongoMediaRepository(database).find_stored_by_id(
        media_id_for("test", file_id)
    )
    assert stored is not None
    store = GridFsMediaRepresentationStore(database)
    handles = stored.representations.handles
    assert stored.representations.display is not None
    assert stored.representations.thumbnails
    for handle in handles:
        with store.open_representation(handle).content as content:
            assert content.read()


def test_reconcile_lists_and_deletes_only_unreferenced_representations(
    tmp_path: Path, media_database: Database, capsys: pytest.CaptureFixture[str]
) -> None:
    seed(media_database, ("Msk.7222", "Msk.7223"))
    run(
        media_database, arguments("apply", tmp_path, write_manifest(tmp_path), *CONFIRM)
    )
    manifest = write_manifest(tmp_path, (ITEM, SECOND))
    beside_active = orphan_for(
        media_database, "p23/Msk.7222", tmp_path / "Msk.7222_p23.jpg"
    )
    absent = orphan_for(media_database, "p24/Msk.7223", tmp_path / "Msk.7223_p24.jpg")
    capsys.readouterr()

    assert run(media_database, arguments("reconcile", tmp_path, manifest)) == 0
    listed = result(capsys)
    assert listed["counts"] == {"orphaned": 2}
    assert report_lines(str(listed["report"])) == [
        {
            "mediaId": str(media_id_for("test", "p23/Msk.7222")),
            "state": "active",
            "handles": [beside_active],
        },
        {
            "mediaId": str(media_id_for("test", "p24/Msk.7223")),
            "state": "absent",
            "handles": [absent],
        },
    ]

    command = arguments("reconcile", tmp_path, manifest, "--delete", *CONFIRM)
    assert run(media_database, command) == 0
    assert result(capsys)["counts"] == {"deleted": 2}
    assert run(media_database, arguments("reconcile", tmp_path, manifest)) == 0
    assert result(capsys)["counts"] == {"orphaned": 0}
    assert_committed_media_opens(media_database, "p23/Msk.7222")


def test_reconcile_accepts_unrestricted_manifests_when_allowed(
    tmp_path: Path, media_database: Database, capsys: pytest.CaptureFixture[str]
) -> None:
    seed(media_database)
    manifest = write_manifest(tmp_path, [{**ITEM, "authorizedScopes": []}])
    apply = arguments("apply", tmp_path, manifest, UNRESTRICTED, *CONFIRM)
    assert run(media_database, apply) == 0
    orphan = orphan_for(media_database, "p23/Msk.7222", tmp_path / "Msk.7222_p23.jpg")
    capsys.readouterr()

    assert run(media_database, arguments("reconcile", tmp_path, manifest)) == 1
    assert "authorizedScopes must not be empty" in captured(capsys)[1]

    listing = arguments("reconcile", tmp_path, manifest, UNRESTRICTED)
    assert run(media_database, listing) == 0
    listed = result(capsys)
    assert listed["counts"] == {"orphaned": 1}
    assert report_lines(str(listed["report"]))[0]["handles"] == [orphan]

    deleting = [*listing, "--delete", *CONFIRM]
    assert run(media_database, deleting) == 0
    assert result(capsys)["counts"] == {"deleted": 1}
    assert_committed_media_opens(media_database, "p23/Msk.7222")


def test_reconcile_reads_from_the_primary(
    tmp_path: Path,
    media_database: Database,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed(media_database)
    run(
        media_database, arguments("apply", tmp_path, write_manifest(tmp_path), *CONFIRM)
    )
    manifest = write_manifest(tmp_path)
    find_orphans = import_manifest.find_orphans
    seen: list[object] = []

    def recording(
        database: Database, manifest: Manifest
    ) -> Sequence[OrphanedRepresentations]:
        seen.append(database.read_preference)
        return find_orphans(database, manifest)

    monkeypatch.setattr(import_manifest, "find_orphans", recording)
    capsys.readouterr()
    secondary = media_database.with_options(
        read_preference=ReadPreference.SECONDARY_PREFERRED
    )
    command = arguments("reconcile", tmp_path, manifest, "--delete", *CONFIRM)
    assert run(secondary, command) == 0
    assert result(capsys)["counts"] == {"deleted": 0}
    assert seen == [ReadPreference.PRIMARY]
    assert_committed_media_opens(media_database, "p23/Msk.7222")


def test_reconcile_leaves_media_pending_deletion_to_the_deletion_workflow(
    tmp_path: Path, media_database: Database, capsys: pytest.CaptureFixture[str]
) -> None:
    seed(media_database)
    manifest = write_manifest(tmp_path)
    run(media_database, arguments("apply", tmp_path, manifest, *CONFIRM))
    MongoMediaRepository(media_database).delete(media_id_for("test", "p23/Msk.7222"))
    capsys.readouterr()

    assert run(media_database, arguments("reconcile", tmp_path, manifest)) == 0
    assert result(capsys)["counts"] == {"orphaned": 0}


def test_an_unconfirmable_commit_reports_its_handles(
    tmp_path: Path,
    media_database: Database,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed(media_database)
    manifest = write_manifest(tmp_path)

    find_stored_by_id = MongoMediaRepository.find_stored_by_id
    attempted: list[MediaId] = []

    def lost(self: MongoMediaRepository, media: StoredMedia) -> MediaId:
        attempted.append(media.media.id)
        raise AutoReconnect("connection lost")

    def unreachable(
        self: MongoMediaRepository, media_id: MediaId
    ) -> Optional[StoredMedia]:
        if not attempted:
            return find_stored_by_id(self, media_id)
        raise AutoReconnect("server unreachable")

    monkeypatch.setattr(MongoMediaRepository, "create", lost)
    monkeypatch.setattr(MongoMediaRepository, "find_stored_by_id", unreachable)
    assert run(media_database, arguments("apply", tmp_path, manifest, *CONFIRM)) == 1
    assert "could not be confirmed" in captured(capsys)[1]
    report = next(tmp_path.glob("manifest.apply.*.report.jsonl"))
    [line] = report_lines(str(report))
    media_id = str(media_id_for("test", "p23/Msk.7222"))
    registered = {
        record["_id"]
        for record in media_database[HANDLE_COLLECTION].find(
            {"handle.mediaId": media_id, "deleted": False}
        )
    }
    assert line["outcome"] == "uncertain"
    assert line["mediaId"] == media_id
    assert set(cast(list[str], line["handles"])) == registered
    assert len(registered) == 5
