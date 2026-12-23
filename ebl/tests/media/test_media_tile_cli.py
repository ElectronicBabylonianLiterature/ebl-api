import argparse
import os
import runpy
import sys
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from typing import BinaryIO
from unittest.mock import patch
from uuid import UUID

import pytest
from pymongo.database import Database

from ebl.media.application.media_tiles import TileSet
from ebl.media.domain import MediaId, MediaRepresentation, MediaRepresentations
from ebl.media.infrastructure import tile_preparation
from ebl.media.infrastructure.media_documents import stored_document
from ebl.media.infrastructure.photo_tiles import BuiltTiles, TileSink
from ebl.tests.media.factories import (
    DEFAULT_MEDIA_ID,
    SECOND_PHOTO_MEDIA_ID,
    checksum,
    media_id,
    photo_media,
    stored_media,
)
from scripts import build_media_tiles as worker


def large_photo(identifier: str) -> dict:
    original = MediaRepresentation("image/jpeg", 8001, 5000, 4000, checksum())
    photo = photo_media(
        media_id_=identifier, media_representations=MediaRepresentations(original)
    )
    return stored_document(stored_media(photo, identifier))


def invoke(database: Database, *options: str) -> int:
    arguments = ["build_media_tiles", "--database", database.name, *options]
    with (
        patch.object(sys, "argv", arguments),
        patch.dict(os.environ, MONGODB_URI="mongodb://unused.invalid/test"),
        patch.object(worker, "MongoClient") as client,
    ):
        connection = client.return_value.__enter__.return_value
        connection.get_default_database.return_value = database
        return worker.main()


def test_invalid_second_identifier_rejected_before_connection() -> None:
    arguments = [
        "build_media_tiles",
        "--database",
        "test",
        "--apply",
        "--media-id",
        DEFAULT_MEDIA_ID,
        "--media-id",
        "bad",
    ]
    with (
        patch.object(sys, "argv", arguments),
        patch.object(worker, "MongoClient") as client,
        pytest.raises(SystemExit) as error,
    ):
        worker.main()
    assert error.value.code == 2
    client.assert_not_called()


def test_database_mismatch_stops_entrypoint_before_processing(
    media_database: Database,
) -> None:
    arguments = ["build_media_tiles", "--database", "wrong", "--all-large", "--apply"]
    with (
        patch.object(sys, "argv", arguments),
        patch.dict(os.environ, MONGODB_URI="mongodb://unused.invalid/test"),
        patch("pymongo.MongoClient") as client,
        redirect_stderr(StringIO()) as errors,
        pytest.raises(SystemExit) as error,
    ):
        connection = client.return_value.__enter__.return_value
        connection.get_default_database.return_value = media_database
        runpy.run_path(worker.__file__, run_name="__main__")
    assert error.value.code == 2
    assert "Database name must match" in errors.getvalue()


def test_all_large_pages_past_sixty_four_without_repeating(
    media_database: Database,
) -> None:
    identifiers = [str(UUID(int=index)) for index in range(65)]
    collection = media_database["media"]
    collection.insert_many([large_photo(value) for value in reversed(identifiers)])
    collection.insert_one(stored_document(stored_media(photo_media())))
    retired = large_photo(SECOND_PHOTO_MEDIA_ID)
    retired["state"] = "deleted"
    collection.insert_one(retired)
    selection = worker.candidates(media_database, argparse.Namespace(media_id=None))
    assert [str(identifier) for identifier in selection] == identifiers


def test_dry_run_counts_once_with_duplicate_ids_and_writes_nothing(
    media_database: Database,
) -> None:
    media_database["media"].insert_one(large_photo(DEFAULT_MEDIA_ID))

    def build(
        source: BinaryIO, original: MediaRepresentation, emit: TileSink
    ) -> BuiltTiles:
        emit(1, 0, 0, b"tile")
        return BuiltTiles(TileSet(8001, 5000, 1, 4001, 2500), b"preview")

    with (
        patch.object(tile_preparation, "GridFsMediaRepresentationStore"),
        patch.object(tile_preparation, "build_tiles", side_effect=build) as encode,
        redirect_stdout(StringIO()) as captured,
    ):
        options = ["--media-id", DEFAULT_MEDIA_ID] * 2
        assert invoke(media_database, *options) == 0
    encode.assert_called_once()
    output = captured.getvalue()
    assert output.count(DEFAULT_MEDIA_ID) == 1
    assert "dry run" in output and "11 bytes" in output
    assert media_database["mediaTiles"].count_documents({}) == 0


def test_rejected_targets_never_publish(media_database: Database) -> None:
    with pytest.raises(ValueError, match="Missing or inactive"):
        worker.prepare(media_database, media_id(), apply=True)
    media_database["media"].insert_one(stored_document(stored_media(photo_media())))
    with pytest.raises(ValueError, match="Expected large JPEG"):
        worker.prepare(media_database, media_id(), apply=True)
    assert media_database["mediaTiles"].count_documents({}) == 0


def test_apply_reports_failure_and_processes_next_id(
    media_database: Database,
) -> None:
    def process(database: Database, identifier: MediaId, *, apply: bool) -> str:
        assert apply
        if str(identifier) == DEFAULT_MEDIA_ID:
            raise OSError("Temporary\nread error")
        return "published"

    with (
        patch.object(worker, "prepare", side_effect=process),
        redirect_stdout(StringIO()) as output,
    ):
        status = invoke(
            media_database,
            "--apply",
            "--media-id",
            DEFAULT_MEDIA_ID,
            "--media-id",
            SECOND_PHOTO_MEDIA_ID,
        )
    assert status == 1
    assert output.getvalue().splitlines() == [
        f"{DEFAULT_MEDIA_ID} failed (OSError) Temporary read error",
        f"{SECOND_PHOTO_MEDIA_ID} published",
    ]


@pytest.mark.parametrize("apply", [False, True])
def test_reconciliation_obeys_apply_flag(media_database: Database, apply: bool) -> None:
    options = ["--reconcile"]
    if apply:
        options.append("--apply")
    with (
        patch.object(worker, "reconcile", return_value=2) as reconcile,
        redirect_stdout(StringIO()) as output,
    ):
        assert invoke(media_database, *options) == 0
    reconcile.assert_called_once()
    assert reconcile.call_args.args[0].name == media_database.name
    assert reconcile.call_args.kwargs == {"apply": apply}
    assert "2 abandoned generations" in output.getvalue()
