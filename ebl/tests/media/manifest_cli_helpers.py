import io
import json
from pathlib import Path
from typing import Iterable, Optional, cast

import pytest

from PIL import Image
from pymongo.database import Database

ITEM: dict[str, object] = {
    "file": "Msk.7222_p23.jpg",
    "fileId": "p23/Msk.7222",
    "fragments": ["Msk.7222"],
    "references": [{"id": "arnaud1985textes", "pages": "23"}],
    "authorizedScopes": ["read:ARNAUD-media"],
}
SECOND: dict[str, object] = {
    **ITEM,
    "file": "Msk.7223_p24.jpg",
    "fileId": "p24/Msk.7223",
    "fragments": ["Msk.7223"],
}


class BorrowedClient:
    def __init__(self, database: Database) -> None:
        self.database = database

    def __enter__(self) -> "BorrowedClient":
        return self

    def __exit__(self, *exc: object) -> Optional[bool]:
        return None

    def __getitem__(self, name: str) -> Database:
        return self.database


def write_image(path: Path) -> None:
    buffer = io.BytesIO()
    Image.new("L", (300, 200), 255).save(buffer, format="JPEG")
    path.write_bytes(buffer.getvalue())


def write_manifest(
    tmp_path: Path, items: Iterable[dict[str, object]] = (ITEM,)
) -> Path:
    path = tmp_path / "manifest.json"
    entries = list(items)
    path.write_text(json.dumps({"system": "test", "items": entries}), "utf-8")
    for entry in entries:
        write_image(tmp_path / str(entry["file"]))
    return path


def arguments(command: str, tmp_path: Path, manifest: Path, *extra: str) -> list[str]:
    images = [] if command == "reconcile" else ["--images", str(tmp_path)]
    return [
        command,
        "--manifest",
        str(manifest),
        *images,
        "--database",
        "ebldev",
        "--uri-env",
        "TEST_MONGODB_URI",
        *extra,
    ]


def seed(database: Database, fragments: Iterable[str] = ("Msk.7222",)) -> None:
    database["fragments"].insert_many([{"_id": number} for number in fragments])
    database["bibliography"].insert_one({"_id": "arnaud1985textes"})


def report_lines(path: str) -> list[dict[str, object]]:
    return [json.loads(line) for line in Path(path).read_text("utf-8").splitlines()]


def captured(capsys: pytest.CaptureFixture[str]) -> tuple[str, str]:
    return cast(tuple[str, str], capsys.readouterr())
