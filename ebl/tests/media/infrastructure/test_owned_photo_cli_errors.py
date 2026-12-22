import runpy
import sys
from typing import cast
from unittest.mock import call, patch

import pytest
from pymongo.database import Database

from ebl.media.domain import MediaId
from ebl.media.infrastructure.owned_photo_migration import OwnedPhotoMigration
from ebl.tests.media.factories import DEFAULT_MEDIA_ID, SECOND_PHOTO_MEDIA_ID, media_id
from scripts import migrate_media_originals


@pytest.mark.parametrize(
    "selection",
    [
        ["--all-photos"],
        ["--media-id", DEFAULT_MEDIA_ID, "--media-id", SECOND_PHOTO_MEDIA_ID],
    ],
)
def test_recovery_requires_one_explicit_photo_before_connecting(
    selection: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    arguments = ["migrate", "--database", "test", "--source-file", "recovered.jpg"]
    with (
        patch.object(sys, "argv", [*arguments, *selection]),
        patch.object(migrate_media_originals, "MongoClient") as client,
        pytest.raises(SystemExit) as stopped,
    ):
        migrate_media_originals.main()
    assert stopped.value.code == 2
    _, standard_error = cast(tuple[str, str], capsys.readouterr())
    assert "--source-file requires exactly one --media-id" in standard_error
    client.assert_not_called()


def fail_migration(identifier: MediaId, **_options: object) -> None:
    if identifier == media_id(SECOND_PHOTO_MEDIA_ID):
        raise ValueError("bad\n  " + "x" * 200)
    raise RuntimeError("private detail")


def test_entrypoint_deduplicates_ids_and_bounds_each_failure(
    media_database: Database,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    identifiers = [SECOND_PHOTO_MEDIA_ID, DEFAULT_MEDIA_ID, SECOND_PHOTO_MEDIA_ID]
    arguments = ["migrate", "--database", media_database.name]
    for identifier in identifiers:
        arguments.extend(["--media-id", identifier])
    monkeypatch.setattr(sys, "argv", arguments)
    monkeypatch.setenv("MONGODB_URI", "mongodb://unused.invalid/test")
    with (
        patch("pymongo.MongoClient") as client,
        patch.object(
            OwnedPhotoMigration, "migrate", side_effect=fail_migration
        ) as migrate,
        pytest.raises(SystemExit) as stopped,
    ):
        connection = client.return_value.__enter__.return_value
        connection.get_default_database.return_value = media_database
        runpy.run_path(migrate_media_originals.__file__, run_name="__main__")
    assert stopped.value.code == 1
    assert migrate.call_args_list == [
        call(media_id(SECOND_PHOTO_MEDIA_ID), apply=False, source=None),
        call(media_id(), apply=False, source=None),
    ]
    standard_output, _ = cast(tuple[str, str], capsys.readouterr())
    assert standard_output.splitlines() == [
        f"{SECOND_PHOTO_MEDIA_ID} failed (ValueError) bad " + "x" * 156,
        f"{DEFAULT_MEDIA_ID} failed (RuntimeError)",
    ]
