import json
from collections.abc import Callable
from io import StringIO
from pathlib import Path
from typing import cast

import pytest
from PIL import Image
from pymongo.database import Database

from ebl.media.application.backfill_plan import BackfillPolicy, ExifCreditEncoding
from ebl.tests.media.backfill.conftest import image_bytes
from ebl.tests.media.backfill.test_backfill_cli import captured_main, command


@pytest.fixture
def credit_plan_paths(
    legacy_photo: Callable, migration_factory: Callable, tmp_path: Path
) -> tuple[Path, Path]:
    exif = Image.Exif()
    exif[315] = b"Studio \xc2\xa9"
    legacy_photo(content=image_bytes(exif=exif.tobytes()))
    migration_factory()
    return tmp_path / "plan.jsonl", tmp_path / "apply.jsonl"


@pytest.mark.parametrize(
    "case",
    [
        (None, "Studio Â©", {}),
        ("latin-1", "Studio Â©", {}),
        ("utf-8", "Studio ©", {"exifCreditEncoding": "utf-8"}),
    ],
)
def test_plan_and_resume_with_selected_credit_encoding(
    database: Database,
    credit_plan_paths: tuple[Path, Path],
    command_output: StringIO,
    case: tuple[str | None, str, dict[str, str]],
) -> None:
    encoding, expected_credit, serialized_policy = case
    plan, report = credit_plan_paths
    encoding_option = ["--exif-credit-encoding", encoding] if encoding else []

    dry_run = command(database, "dry-run", "--report", str(plan), *encoding_option)
    assert captured_main(command_output, dry_run) == 0
    header, row, _complete = map(
        json.loads, plan.read_text(encoding="utf-8").splitlines()
    )
    assert header["policy"] == {
        "generatePreviews": False,
        "mapAttribution": True,
        "maxFileSize": 536_870_912,
        "maxPixels": 40_000_000,
        "primaryPolicy": "preserve",
        **serialized_policy,
    }
    assert row["inspectedPhotos"][0]["attributionEvidence"] == {
        "Artist": expected_credit
    }

    apply = command(
        database,
        "apply",
        "--plan",
        str(plan),
        "--report",
        str(report),
        "--confirm-database",
        database.name,
        "--confirm-source-writes-paused",
    )
    assert captured_main(command_output, apply) == 0
    assert captured_main(command_output, [*apply, "--resume"]) == 0
    stored = database.media.find_one()
    assert stored is not None
    assert stored["attribution"] == f"Artist: {expected_credit}"


def test_refuses_unknown_encoding_in_plan_policy() -> None:
    with pytest.raises(ValueError, match="ExifCreditEncoding"):
        BackfillPolicy.of(
            dict(BackfillPolicy().document(), exifCreditEncoding="unknown")
        )


def test_refuses_string_encoding_in_direct_policy() -> None:
    with pytest.raises(ValueError, match="Unsupported EXIF credit encoding"):
        BackfillPolicy(exif_credit_encoding=cast(ExifCreditEncoding, "utf-8"))
