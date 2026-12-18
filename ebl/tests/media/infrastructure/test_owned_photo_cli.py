import os
import sys
from io import StringIO
from unittest.mock import patch

import pytest
from bson import ObjectId

from ebl.media.infrastructure.owned_photo_migration import OwnedPhotoMigration
from ebl.tests.media.factories import media_id
from ebl.tests.media.infrastructure.test_owned_photo_migration import (
    seed,
)
from ebl.tests.media.infrastructure.persistence_helpers import image_bytes
from scripts import migrate_media_originals as cli


@pytest.mark.parametrize("scenario", ["missing", "wrong-db", "dry-run", "apply"])
def test_cli(migration: OwnedPhotoMigration, scenario: str) -> None:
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
        patch.object(sys, "stdout", StringIO()) as stdout,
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
            output = stdout.getvalue()
            assert str(media_id()) in output
            assert ("unavailable" in output) == (scenario == "missing")
    assert database["media.files"].count_documents({}) == (
        3 if scenario == "apply" else 0
    )
