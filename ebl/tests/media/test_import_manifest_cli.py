import io
import json
from pathlib import Path
from typing import Optional

import pytest
from PIL import Image
from pymongo.database import Database

from ebl.io.media.import_manifest import main

ITEM = {
    "file": "Msk.7222_p23.jpg",
    "fileId": "p23/Msk.7222",
    "fragments": ["Msk.7222"],
    "references": ["arnaud1985textes"],
    "authorizedScopes": ["read:ARNAUD-media"],
}


class BorrowedClient:
    def __init__(self, database) -> None:
        self.database = database

    def __enter__(self) -> "BorrowedClient":
        return self

    def __exit__(self, *exc: object) -> Optional[bool]:
        return None

    def __getitem__(self, name: str) -> Database:
        return self.database


def write_manifest(tmp_path: Path, items=(ITEM,)) -> Path:
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps({"system": "test", "items": list(items)}), "utf-8")
    buffer = io.BytesIO()
    Image.new("L", (300, 200), 255).save(buffer, format="JPEG")
    (tmp_path / "Msk.7222_p23.jpg").write_bytes(buffer.getvalue())
    return path


def arguments(tmp_path: Path, manifest: Path, *extra: str) -> list[str]:
    return [
        *extra[:1],
        "--manifest",
        str(manifest),
        "--images",
        str(tmp_path),
        "--database",
        "ebldev",
        "--uri-env",
        "TEST_MONGODB_URI",
        *extra[1:],
    ]


@pytest.fixture
def uri(monkeypatch) -> None:
    monkeypatch.setenv("TEST_MONGODB_URI", "mongodb://unused")


def test_dry_run_reports_each_item(tmp_path, database, uri, capsys) -> None:
    database["fragments"].insert_one({"_id": "Msk.7222"})
    database["bibliography"].insert_one({"_id": "arnaud1985textes"})
    manifest = write_manifest(tmp_path)

    code = main(
        arguments(tmp_path, manifest, "dry-run"),
        lambda _: BorrowedClient(database),
    )

    result = json.loads(capsys.readouterr().out)
    assert code == 0
    assert result["counts"] == {"would-create": 1}
    report = Path(result["report"]).read_text("utf-8").splitlines()
    assert json.loads(report[0])["outcome"] == "would-create"


def test_dry_run_flags_blocked_items(tmp_path, database, uri, capsys) -> None:
    manifest = write_manifest(tmp_path)
    code = main(
        arguments(tmp_path, manifest, "dry-run"),
        lambda _: BorrowedClient(database),
    )
    assert code == 2
    assert json.loads(capsys.readouterr().out)["counts"] == {"blocked": 1}


@pytest.mark.parametrize(
    "extra, message",
    [
        (("apply", "--confirm-database", "ebl"), "--confirm-database"),
        (("dry-run", "--report", "MANIFEST"), "overwrite the manifest"),
    ],
)
def test_invalid_arguments_stop_before_connecting(
    tmp_path, uri, capsys, extra, message
) -> None:
    manifest = write_manifest(tmp_path)
    extra = tuple(str(manifest) if part == "MANIFEST" else part for part in extra)

    def no_client(_: str):
        raise AssertionError("must not connect")

    assert main(arguments(tmp_path, manifest, *extra), no_client) == 1
    assert message in capsys.readouterr().err


def test_missing_uri_and_bad_manifest_are_reported(tmp_path, capsys) -> None:
    manifest = write_manifest(tmp_path, [{**ITEM, "authorizedScopes": []}])
    assert main(arguments(tmp_path, manifest, "dry-run")) == 1
    assert "environment variable is unset" in capsys.readouterr().err
