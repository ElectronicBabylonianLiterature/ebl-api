import os
import sys
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import attr
import pytest
from bson import ObjectId
from gridfs import GridFS
from PIL import Image
from pymongo.database import Database
from pymongo.errors import AutoReconnect

from ebl.common.domain.scopes import Scope
from ebl.errors import ConflictError
from ebl.media.application.media_errors import StoredRepresentationMissingError
from ebl.media.application.media_stored import StoredMedia, StoredMediaRepresentations
from ebl.media.application.media_tiles import revision_for
from ebl.media.domain import MediaRepresentations
from ebl.media.infrastructure.grid_fs_media_representation_store import (
    GridFsMediaRepresentationStore,
)
from ebl.media.infrastructure.legacy_media_handles import (
    LegacyRepresentationAdoption,
    legacy_import_source,
)
from ebl.media.infrastructure.mongo_media_repository import MongoMediaRepository
from ebl.media.infrastructure.owned_photo_migration import OwnedPhotoMigration
from ebl.tests.media.factories import association, media_id, photo_media
from ebl.tests.media.infrastructure.persistence_helpers import (
    image_bytes,
    image_representation,
)
from scripts import migrate_media_originals as cli


@pytest.fixture
def migration(media_database: Database) -> OwnedPhotoMigration:
    migration = OwnedPhotoMigration(media_database)
    migration.repository.create_indexes()
    migration.store.create_indexes()
    return migration


def seed(
    migration: OwnedPhotoMigration, content: bytes, width=8, height=6
) -> StoredMedia:
    file_id = GridFS(migration.database, "photos").put(content)
    mime = "image/png" if content.startswith(b"\x89PNG") else "image/jpeg"
    rep = attr.evolve(image_representation(content, mime), width=width, height=height)
    original = migration.store.adopt_legacy(
        LegacyRepresentationAdoption(media_id(), "photos", file_id, rep)
    )
    photo = photo_media(
        media_representations=MediaRepresentations(rep),
        associations=(association(), association(fragment_id="K.2", is_primary=False)),
        import_source=legacy_import_source("photos", file_id),
    )
    stored = StoredMedia(
        attr.evolve(photo, authorized_scopes=(Scope.READ_CAIC_FRAGMENTS,)),
        StoredMediaRepresentations(original),
    )
    migration.repository.create(stored)
    return stored


def test_exact_recovery_and_retry(migration: OwnedPhotoMigration, tmp_path: Path):
    original = seed(migration, image_bytes())
    db = migration.database
    assert not migration.store.is_owned(original.representations.original)
    assert "dry run" in migration.migrate(media_id())
    assert db["media.files"].count_documents({}) == 0
    db.mediaFiles.update_one(
        {"_id": original.representations.original.value},
        {"$set": {"fileId": ObjectId()}},
    )
    with pytest.raises(StoredRepresentationMissingError):
        migration.migrate(media_id(), apply=True)
    source = tmp_path / "recovered.png"
    source.write_bytes(image_bytes()[:-1] + b"X")
    with pytest.raises(ValueError, match="checksum"):
        migration.migrate(media_id(), apply=True, source=source)
    assert migration.repository.find_stored_by_id(media_id()) == original
    source.write_bytes(image_bytes())
    migration.migrate(media_id(), apply=True, source=source)
    current = migration.repository.find_stored_by_id(media_id())
    assert current and current.representations.display
    assert all(map(migration.store.is_owned, current.representations.handles))
    assert (
        attr.evolve(current.media, representations=original.media.representations)
        == original.media
    )
    assert revision_for(current.media) == revision_for(original.media)
    with migration.store.open_representation(
        current.representations.original
    ).content as stream:
        assert stream.read() == source.read_bytes()
    expected = "already owned and verified"
    assert migration.migrate(media_id(), apply=True, source=source) == expected
    assert migration.migrate(media_id(), apply=True) == expected
    assert db["media.files"].count_documents({}) == 2
    assert db["photos.files"].count_documents({}) == 1
    assert (
        db.mediaFiles.count_documents({"ownership": "borrowed", "deleted": False}) == 1
    )


@pytest.mark.parametrize("damage", ["metadata", "bytes"])
def test_migration_regenerates_unproven_preview(
    migration: OwnedPhotoMigration, damage: str
):
    seed(migration, image_bytes())
    migration.migrate(media_id(), apply=True)
    stored = migration.repository.find_stored_by_id(media_id())
    assert stored and stored.representations.display
    original, display = stored.representations.original, stored.representations.display
    if damage == "metadata":
        migration.database.mediaFiles.update_one(
            {"_id": display.value}, {"$unset": {"sourceChecksum": 1}}
        )
        assert not migration.store.has_verified_display(original, display)
    else:
        record = migration.database.mediaFiles.find_one({"_id": display.value})
        assert record
        migration.database["media.chunks"].update_one(
            {"files_id": record["fileId"], "n": 0},
            {"$set": {"data": b"x" * display.representation.file_size}},
        )
        assert migration.store.has_verified_display(original, display)
    assert migration.migrate(media_id()) == "dry run, verified"
    assert migration.repository.find_stored_by_id(media_id()) == stored
    migration.migrate(media_id(), apply=True)
    current = migration.repository.find_stored_by_id(media_id())
    assert current and current.representations.original == original
    refreshed = current.representations.display
    assert refreshed is not None and refreshed != display
    assert migration.store.has_verified_display(original, refreshed)


@pytest.mark.parametrize("invalid", [False, True])
def test_oversized_exif_jpeg_requires_strict_decode(
    migration: OwnedPhotoMigration, invalid: bool
):
    output = BytesIO()
    exif = Image.Exif()
    exif[274] = 6
    with Image.new("L", (8001, 5000)) as image:
        image.save(output, "JPEG", exif=exif)
    content = output.getvalue()
    if invalid:
        # Keep valid frame dimensions, markers, and SHA-256 but truncate entropy.
        content = content[:-400] + content[-2:]
    original = seed(migration, content, 8001, 5000)
    if invalid:
        with pytest.raises(ValueError, match="jpeg-failed"):
            migration.migrate(media_id(), apply=True)
        assert migration.repository.find_stored_by_id(media_id()) == original
        return
    migration.migrate(media_id(), apply=True)
    current = migration.repository.find_stored_by_id(media_id())
    assert current and current.media == original.media
    assert migration.store.is_owned(current.representations.original)
    for handle in (original.representations.original, current.representations.original):
        with migration.store.open_representation(handle).content as stream:
            assert stream.read() == content


def test_corrupt_upload_never_published(migration: OwnedPhotoMigration):
    original = seed(migration, image_bytes())
    write = GridFsMediaRepresentationStore.write_original

    def corrupt(store, request):
        handle = write(store, request)
        migration.database["media.chunks"].update_one(
            {}, {"$set": {"data": b"x" * len(image_bytes())}}
        )
        return handle

    with (
        patch.object(GridFsMediaRepresentationStore, "write_original", corrupt),
        pytest.raises(ValueError, match="checksum"),
    ):
        migration.migrate(media_id(), apply=True)
    assert migration.repository.find_stored_by_id(media_id()) == original
    assert migration.database["media.files"].count_documents({}) == 0


def test_unknown_commit_preserves_published_files(migration: OwnedPhotoMigration):
    seed(migration, image_bytes())
    publish = MongoMediaRepository.publish_owned_photo

    def lost_ack(repository, expected, replacement):
        publish(repository, expected, replacement)
        raise AutoReconnect("unknown commit result")

    with (
        patch.object(MongoMediaRepository, "publish_owned_photo", lost_ack),
        pytest.raises(AutoReconnect),
    ):
        migration.migrate(media_id(), apply=True)
    assert migration.migrate(media_id(), apply=True) == "already owned and verified"
    assert migration.database["media.files"].count_documents({}) == 2


def test_changed_target_during_upload_is_not_overwritten(
    migration: OwnedPhotoMigration,
):
    original = seed(migration, image_bytes())
    publish = MongoMediaRepository.publish_owned_photo

    def changed(repository, expected, replacement):
        repository.delete(media_id())
        publish(repository, expected, replacement)

    with (
        patch.object(MongoMediaRepository, "publish_owned_photo", changed),
        pytest.raises(ConflictError),
    ):
        migration.migrate(media_id(), apply=True)
    assert migration.repository.find_stored_by_id(media_id()) is None
    assert migration.database["media.files"].count_documents({}) == 0
    with migration.store.open_representation(
        original.representations.original
    ).content as stream:
        assert stream.read() == image_bytes()


@pytest.mark.parametrize("scenario", ["missing", "wrong-db", "dry-run", "apply"])
def test_cli(migration: OwnedPhotoMigration, scenario, capsys):
    original = seed(migration, image_bytes())
    database = migration.database
    arguments = ["migrate", "--database", database.name, "--all-photos"]
    if scenario != "dry-run":
        arguments.append("--apply")
    if scenario == "missing":
        database.mediaFiles.update_one(
            {"_id": original.representations.original.value},
            {"$set": {"fileId": ObjectId()}},
        )
    if scenario == "wrong-db":
        arguments[2] = "other"
    with (
        patch.object(sys, "argv", arguments),
        patch.dict(os.environ, MONGODB_URI="mongodb://unused.invalid/test"),
        patch.object(cli, "MongoClient") as client,
    ):
        client.return_value.__enter__.return_value.get_default_database.return_value = (
            database
        )
        if scenario == "wrong-db":
            with pytest.raises(SystemExit):
                cli.main()
        else:
            assert cli.main() == int(scenario == "missing")
            output = capsys.readouterr().out
            assert str(media_id()) in output
            assert ("unavailable" in output) == (scenario == "missing")
    assert database["media.files"].count_documents({}) == (
        2 if scenario == "apply" else 0
    )
