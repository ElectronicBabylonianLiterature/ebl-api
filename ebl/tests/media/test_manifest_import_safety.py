import io
from pathlib import Path

import pytest
from PIL import Image

from ebl.media.infrastructure.manifest_import import ManifestImport, summary
from ebl.media.infrastructure.manifest_parsing import parse_manifest
from ebl.tests.media.in_memory_media import (
    InMemoryMediaRepository,
    InMemoryRepresentationStore,
)

SYSTEM = "arnaud-emar-vi-copies"


def write_image(path: Path) -> None:
    buffer = io.BytesIO()
    Image.new("L", (300, 200), 255).save(buffer, format="JPEG")
    path.write_bytes(buffer.getvalue())


def manifest(file: str = "Msk.7222_p23.jpg"):
    return parse_manifest(
        {
            "system": SYSTEM,
            "items": [
                {
                    "file": file,
                    "fileId": "p23/Msk.7222",
                    "fragments": ["Msk.7222"],
                    "references": ["arnaud1985textes"],
                    "authorizedScopes": ["read:ARNAUD-media"],
                }
            ],
        }
    )


def importer(images: Path, repository=None, store=None) -> ManifestImport:
    return ManifestImport(
        repository or InMemoryMediaRepository(),
        store or InMemoryRepresentationStore(),
        images,
        missing_fragments=lambda numbers: set(),
        missing_references=lambda ids: set(),
    )


@pytest.mark.parametrize("file", ["../outside.jpg", "/etc/hostname"])
def test_files_outside_the_images_directory_are_blocked(tmp_path, file) -> None:
    images = tmp_path / "images"
    images.mkdir()
    write_image(tmp_path / "outside.jpg")
    outcomes = importer(images).run(manifest(file))
    assert outcomes[0].outcome == "blocked"
    assert "outside the images directory" in outcomes[0].reason


def test_already_imported_items_are_skipped_even_if_sources_are_gone(
    tmp_path,
) -> None:
    write_image(tmp_path / "Msk.7222_p23.jpg")
    repository = InMemoryMediaRepository()
    importer(tmp_path, repository).run(manifest(), dry_run=False)
    (tmp_path / "Msk.7222_p23.jpg").unlink()
    rerun = importer(tmp_path, repository).run(manifest(), dry_run=False)
    assert summary(rerun) == {"already-present": 1}


class FailingAfterCommit(InMemoryMediaRepository):
    def create(self, media):
        super().create(media)
        raise ConnectionError("commit acknowledgement lost")


class FailingBeforeCommit(InMemoryMediaRepository):
    def create(self, media):
        raise ConnectionError("write failed")


def test_lost_commit_acknowledgement_keeps_representations(tmp_path) -> None:
    write_image(tmp_path / "Msk.7222_p23.jpg")
    store = InMemoryRepresentationStore()
    outcomes = importer(tmp_path, FailingAfterCommit(), store).run(
        manifest(), dry_run=False
    )
    assert summary(outcomes) == {"created": 1}
    assert store.deleted_handles == []


def test_failed_create_removes_staged_representations(tmp_path) -> None:
    write_image(tmp_path / "Msk.7222_p23.jpg")
    store = InMemoryRepresentationStore()
    with pytest.raises(ConnectionError):
        importer(tmp_path, FailingBeforeCommit(), store).run(manifest(), dry_run=False)
    assert len(store.deleted_handles) == 5
    assert not any(store.contains(handle) for handle in store.deleted_handles)


def test_decompression_bombs_are_blocked(tmp_path, monkeypatch) -> None:
    write_image(tmp_path / "Msk.7222_p23.jpg")
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 10)
    outcomes = importer(tmp_path).run(manifest())
    assert outcomes[0].outcome == "blocked"
    assert "unreadable image" in outcomes[0].reason
