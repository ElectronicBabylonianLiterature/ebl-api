import io
import json
from pathlib import Path

import pytest
from pymongo.database import Database
from pymongo.errors import AutoReconnect

from ebl.common.domain.scopes import Scope
from ebl.io.media.import_manifest import main
from ebl.media.application.media_errors import MediaAlreadyExistsError
from ebl.media.application.media_stored import (
    OriginalRepresentationWriteRequest,
    StoredMedia,
)
from ebl.media.domain import MediaId, MediaReference
from ebl.media.infrastructure.grid_fs_media_representation_store import (
    HANDLE_COLLECTION,
    GridFsMediaRepresentationStore,
)
from ebl.media.infrastructure.manifest_images import inspect_original
from ebl.media.infrastructure.manifest_parsing import media_id_for
from ebl.media.infrastructure.media_binary_validation import DEFAULT_MAX_FILE_SIZE
from ebl.media.infrastructure.mongo_media_repository import MongoMediaRepository
from ebl.tests.media.manifest_cli_helpers import (
    captured,
    ITEM,
    SECOND,
    BorrowedClient,
    arguments,
    report_lines,
    seed,
    write_manifest,
)

CONFIRM = ("--confirm-database", "ebldev")


@pytest.fixture(autouse=True)
def uri(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TEST_MONGODB_URI", "mongodb://unused")


def run(database: Database, command: list[str]) -> int:
    return main(command, lambda _: BorrowedClient(database))


def result(capsys: pytest.CaptureFixture[str]) -> dict[str, object]:
    return json.loads(captured(capsys)[0])


def test_apply_creates_media_with_scopes_and_citation_details(
    tmp_path: Path, media_database: Database, capsys: pytest.CaptureFixture[str]
) -> None:
    seed(media_database, ("Msk.7222", "Msk.7223"))
    manifest = write_manifest(tmp_path, (ITEM, SECOND))

    code = run(media_database, arguments("apply", tmp_path, manifest, *CONFIRM))

    output = result(capsys)
    assert code == 0
    assert output["counts"] == {"created": 2}
    assert [line["outcome"] for line in report_lines(str(output["report"]))] == [
        "created",
        "created",
    ]
    created = MongoMediaRepository(media_database).find_by_id(
        media_id_for("test", "p23/Msk.7222")
    )
    assert created is not None
    assert created.authorized_scopes == (Scope.READ_ARNAUD_MEDIA,)
    assert created.references == (MediaReference("arnaud1985textes", pages="23"),)
    assert created.representations.display is not None


def test_blocked_apply_creates_nothing(
    tmp_path: Path, media_database: Database, capsys: pytest.CaptureFixture[str]
) -> None:
    seed(media_database)
    manifest = write_manifest(tmp_path, (ITEM, SECOND))

    code = run(media_database, arguments("apply", tmp_path, manifest, *CONFIRM))

    assert code == 1
    assert "blocked or conflicting" in captured(capsys)[1]
    assert media_database["media"].count_documents({}) == 0
    assert media_database[HANDLE_COLLECTION].count_documents({}) == 0


def test_failure_after_a_record_is_reported_and_a_rerun_completes(
    tmp_path: Path,
    media_database: Database,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed(media_database, ("Msk.7222", "Msk.7223"))
    manifest = write_manifest(tmp_path, (ITEM, SECOND))
    create = MongoMediaRepository.create
    calls: list[str] = []

    def fail_second(self: MongoMediaRepository, media: StoredMedia) -> MediaId:
        calls.append(str(media.media.id))
        if len(calls) == 2:
            raise AutoReconnect("connection lost")
        return create(self, media)

    monkeypatch.setattr(MongoMediaRepository, "create", fail_second)
    assert run(media_database, arguments("apply", tmp_path, manifest, *CONFIRM)) == 1
    capsys.readouterr()
    first_report = next(tmp_path.glob("manifest.apply.*.report.jsonl"))
    assert [line["outcome"] for line in report_lines(str(first_report))] == ["created"]
    assert media_database["media"].count_documents({}) == 1
    assert (
        media_database[HANDLE_COLLECTION].count_documents(
            {"handle.mediaId": calls[1], "deleted": False}
        )
        == 0
    )

    monkeypatch.setattr(MongoMediaRepository, "create", create)
    assert run(media_database, arguments("apply", tmp_path, manifest, *CONFIRM)) == 0
    assert result(capsys)["counts"] == {"already-present": 1, "created": 1}
    assert len(report_lines(str(first_report))) == 1


def test_rerun_with_different_scopes_is_conflicting(
    tmp_path: Path, media_database: Database, capsys: pytest.CaptureFixture[str]
) -> None:
    seed(media_database)
    run(
        media_database, arguments("apply", tmp_path, write_manifest(tmp_path), *CONFIRM)
    )
    capsys.readouterr()
    changed = write_manifest(tmp_path, [{**ITEM, "authorizedScopes": []}])

    code = run(
        media_database,
        arguments("dry-run", tmp_path, changed, "--allow-unrestricted"),
    )

    output = result(capsys)
    assert code == 2
    assert output["counts"] == {"conflicting": 1}
    assert "authorized scopes" in str(report_lines(str(output["report"]))[0]["reason"])


def test_media_pending_deletion_is_blocked(
    tmp_path: Path, media_database: Database, capsys: pytest.CaptureFixture[str]
) -> None:
    seed(media_database)
    manifest = write_manifest(tmp_path)
    run(media_database, arguments("apply", tmp_path, manifest, *CONFIRM))
    capsys.readouterr()
    MongoMediaRepository(media_database).delete(media_id_for("test", "p23/Msk.7222"))

    assert run(media_database, arguments("dry-run", tmp_path, manifest)) == 2
    output = result(capsys)
    assert "pending deletion" in str(report_lines(str(output["report"]))[0]["reason"])


def test_late_duplicates_stop_with_a_controlled_error(
    tmp_path: Path,
    media_database: Database,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed(media_database)

    def duplicate(self: MongoMediaRepository, media: StoredMedia) -> MediaId:
        raise MediaAlreadyExistsError(media.media.id)

    monkeypatch.setattr(MongoMediaRepository, "create", duplicate)
    manifest = write_manifest(tmp_path)
    assert run(media_database, arguments("apply", tmp_path, manifest, *CONFIRM)) == 1
    assert "Media import stopped" in captured(capsys)[1]


def test_reconcile_lists_and_deletes_only_unreferenced_representations(
    tmp_path: Path, media_database: Database, capsys: pytest.CaptureFixture[str]
) -> None:
    seed(media_database, ("Msk.7222", "Msk.7223"))
    first = write_manifest(tmp_path)
    run(media_database, arguments("apply", tmp_path, first, *CONFIRM))
    manifest = write_manifest(tmp_path, (ITEM, SECOND))
    store = GridFsMediaRepresentationStore(media_database)
    content = (tmp_path / str(SECOND["file"])).read_bytes()
    orphan = store.write_original(
        OriginalRepresentationWriteRequest(
            media_id_for("test", "p24/Msk.7223"),
            io.BytesIO(content),
            inspect_original(content, DEFAULT_MAX_FILE_SIZE),
        )
    )
    capsys.readouterr()

    assert run(media_database, arguments("reconcile", tmp_path, manifest)) == 0
    listed = result(capsys)
    assert listed["counts"] == {"orphaned": 1}
    assert report_lines(str(listed["report"])) == [
        {
            "mediaId": str(orphan.media_id),
            "state": "absent",
            "handles": [orphan.value],
        }
    ]

    command = arguments("reconcile", tmp_path, manifest, "--delete", *CONFIRM)
    assert run(media_database, command) == 0
    assert result(capsys)["counts"] == {"deleted": 1}
    assert run(media_database, arguments("reconcile", tmp_path, manifest)) == 0
    assert result(capsys)["counts"] == {"orphaned": 0}
    assert MongoMediaRepository(media_database).find_by_id(
        media_id_for("test", "p23/Msk.7222")
    )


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
