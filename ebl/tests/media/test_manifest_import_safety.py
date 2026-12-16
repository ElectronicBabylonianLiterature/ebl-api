import io
from pathlib import Path
from typing import Optional

import pytest
from PIL import Image

from ebl.media.application import StoredMedia
from ebl.media.domain import MediaId
from ebl.media.infrastructure import manifest_images, media_binary_validation
from ebl.media.infrastructure.manifest_import import ManifestChecks, ManifestImport
from ebl.media.infrastructure.manifest_writer import ManifestWriter
from ebl.media.infrastructure.manifest_outcomes import (
    ManifestBlocked,
    UncertainCommit,
    summary,
)
from ebl.media.infrastructure.manifest_parsing import Manifest, parse_manifest
from ebl.tests.media.in_memory_media import (
    InMemoryMediaRepository,
    InMemoryRepresentationStore,
)

SYSTEM = "arnaud-emar-vi-copies"


def write_image(path: Path) -> None:
    buffer = io.BytesIO()
    Image.new("L", (300, 200), 255).save(buffer, format="JPEG")
    path.write_bytes(buffer.getvalue())


def write_animation(path: Path, frames: int = 5) -> None:
    images = [Image.new("RGB", (120, 120), (i * 40, 0, 0)) for i in range(frames)]
    images[0].save(path, format="WEBP", save_all=True, append_images=images[1:])


def item(file: str, file_id: str) -> dict[str, object]:
    return {
        "file": file,
        "fileId": file_id,
        "fragments": ["Msk.7222"],
        "references": [{"id": "arnaud1985textes"}],
        "authorizedScopes": ["read:ARNAUD-media"],
    }


def manifest(file: str = "Msk.7222_p23.jpg", *more: dict[str, object]) -> Manifest:
    return parse_manifest(
        {"system": SYSTEM, "items": [item(file, "p23/Msk.7222"), *more]}
    )


def importer(
    images: Path,
    repository: Optional[InMemoryMediaRepository] = None,
    store: Optional[InMemoryRepresentationStore] = None,
    max_file_size: int = media_binary_validation.DEFAULT_MAX_FILE_SIZE,
) -> ManifestImport:
    return ManifestImport(
        repository or InMemoryMediaRepository(),
        store or InMemoryRepresentationStore(),
        images,
        ManifestChecks(
            lambda numbers: set(),
            lambda ids: set(),
            lambda media_id, source: False,
            max_file_size,
        ),
    )


@pytest.mark.parametrize("file", ["../outside.jpg", "/etc/hostname"])
def test_files_outside_the_images_directory_are_blocked(
    tmp_path: Path, file: str
) -> None:
    images = tmp_path / "images"
    images.mkdir()
    write_image(tmp_path / "outside.jpg")
    outcomes = importer(images).run(manifest(file))
    assert outcomes[0].outcome == "blocked"
    assert "outside the images directory" in outcomes[0].reason


def test_already_imported_items_are_skipped_even_if_sources_are_gone(
    tmp_path: Path,
) -> None:
    write_image(tmp_path / "Msk.7222_p23.jpg")
    repository = InMemoryMediaRepository()
    importer(tmp_path, repository).run(manifest(), dry_run=False)
    (tmp_path / "Msk.7222_p23.jpg").unlink()
    rerun = importer(tmp_path, repository).run(manifest(), dry_run=False)
    assert summary(rerun) == {"already-present": 1}


class FailingAfterCommit(InMemoryMediaRepository):
    def create(self, media: StoredMedia) -> MediaId:
        super().create(media)
        raise ConnectionError("commit acknowledgement lost")


class FailingBeforeCommit(InMemoryMediaRepository):
    def create(self, media: StoredMedia) -> MediaId:
        raise ConnectionError("write failed")


class CommittedByAnotherWriter(InMemoryMediaRepository):
    def __init__(self, store: InMemoryRepresentationStore, content: bytes) -> None:
        super().__init__()
        self.store = store
        self.content = content
        self.racing = False
        self.winner: Optional[StoredMedia] = None

    def create(self, media: StoredMedia) -> MediaId:
        if self.racing:
            self.winner = media
            return super().create(media)
        self.racing = True
        ManifestWriter(self, self.store).create(media.media, self.content)
        raise ConnectionError("duplicate key")


class LookupFails(FailingBeforeCommit):
    def find_stored_by_id(self, media_id: MediaId) -> Optional[StoredMedia]:
        if self.lookups_allowed:
            return super().find_stored_by_id(media_id)
        raise ConnectionError("server unreachable")

    lookups_allowed = True

    def create(self, media: StoredMedia) -> MediaId:
        self.lookups_allowed = False
        return super().create(media)


def test_lost_commit_acknowledgement_keeps_representations(tmp_path: Path) -> None:
    write_image(tmp_path / "Msk.7222_p23.jpg")
    store = InMemoryRepresentationStore()
    outcomes = importer(tmp_path, FailingAfterCommit(), store).run(
        manifest(), dry_run=False
    )
    assert summary(outcomes) == {"created": 1}
    assert store.deleted_handles == []


def test_failed_create_removes_staged_representations(tmp_path: Path) -> None:
    write_image(tmp_path / "Msk.7222_p23.jpg")
    store = InMemoryRepresentationStore()
    with pytest.raises(ConnectionError):
        importer(tmp_path, FailingBeforeCommit(), store).run(manifest(), dry_run=False)
    assert len(store.deleted_handles) == 5
    assert not any(store.contains(handle) for handle in store.deleted_handles)


def test_a_record_from_another_writer_is_not_taken_as_ours(tmp_path: Path) -> None:
    write_image(tmp_path / "Msk.7222_p23.jpg")
    store = InMemoryRepresentationStore()
    repository = CommittedByAnotherWriter(
        store, (tmp_path / "Msk.7222_p23.jpg").read_bytes()
    )
    with pytest.raises(ConnectionError):
        importer(tmp_path, repository, store).run(manifest(), dry_run=False)
    winner = repository.winner
    assert winner is not None
    winning = set(winner.representations.handles)
    assert len(store.deleted_handles) == 5
    assert winning.isdisjoint(store.deleted_handles)
    assert all(store.contains(handle) for handle in winning)
    assert repository.find_stored_by_id(winner.media.id) == winner


def test_an_unconfirmable_commit_keeps_and_reports_the_handles(tmp_path: Path) -> None:
    write_image(tmp_path / "Msk.7222_p23.jpg")
    store = InMemoryRepresentationStore()
    with pytest.raises(UncertainCommit) as raised:
        importer(tmp_path, LookupFails(), store).run(manifest(), dry_run=False)
    assert raised.value.outcome.outcome == "uncertain"
    assert len(raised.value.outcome.handles) == 5
    assert raised.value.outcome.document()["handles"] == list(
        raised.value.outcome.handles
    )
    assert store.deleted_handles == []


def test_decompression_bombs_are_blocked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_image(tmp_path / "Msk.7222_p23.jpg")
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 10)
    outcomes = importer(tmp_path).run(manifest())
    assert outcomes[0].outcome == "blocked"
    assert "unreadable image" in outcomes[0].reason


def test_preflight_applies_the_storage_frame_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_image(tmp_path / "Msk.7222_p23.jpg")
    write_animation(tmp_path / "animated.webp")
    monkeypatch.setattr(media_binary_validation, "MAX_RASTER_PIXELS", 65_000)
    store = InMemoryRepresentationStore()
    repository = InMemoryMediaRepository()
    run = importer(tmp_path, repository, store)
    with pytest.raises(ManifestBlocked) as raised:
        run.run(manifest("Msk.7222_p23.jpg", item("animated.webp", "x")), dry_run=False)
    assert [o.outcome for o in raised.value.outcomes] == ["would-create", "blocked"]
    assert "rejected by media storage" in raised.value.outcomes[1].reason
    assert store.written_originals == []
    assert summary(run.run(manifest(), dry_run=True)) == {"would-create": 1}


def test_preflight_applies_the_storage_file_size_limit(tmp_path: Path) -> None:
    write_image(tmp_path / "Msk.7222_p23.jpg")
    outcomes = importer(tmp_path, max_file_size=10).run(manifest())
    assert outcomes[0].outcome == "blocked"
    assert "file size limit" in outcomes[0].reason


@pytest.mark.parametrize(
    "fmt, size, reason",
    [
        ("GIF", (30, 20), "unsupported image type"),
        ("PNG", (300, 200), "exceeds the pixel limit"),
    ],
)
def test_unsupported_or_oversized_images_are_blocked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fmt: str,
    size: tuple[int, int],
    reason: str,
) -> None:
    Image.new("L", size, 255).save(tmp_path / "image.bin", format=fmt)
    monkeypatch.setattr(manifest_images, "MAX_PIXELS", 1_000)
    outcomes = importer(tmp_path).run(manifest("image.bin"))
    assert outcomes[0].outcome == "blocked"
    assert reason in outcomes[0].reason


def test_oversized_webp_is_rejected_before_it_is_opened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_animation(tmp_path / "large.webp", frames=1)
    monkeypatch.setattr(manifest_images, "MAX_PIXELS", 1_000)

    def never_opened(*args: object, **kwargs: object) -> Image.Image:
        raise AssertionError("opened with Pillow")

    monkeypatch.setattr(manifest_images.Image, "open", never_opened)
    outcomes = importer(tmp_path).run(manifest("large.webp"))
    assert outcomes[0].outcome == "blocked"
    assert "exceeds the pixel limit" in outcomes[0].reason


def test_malformed_webp_headers_are_blocked(tmp_path: Path) -> None:
    (tmp_path / "broken.webp").write_bytes(
        b"RIFF\xff\xff\x00\x00WEBPVP8 " + b"\x00" * 20
    )
    outcomes = importer(tmp_path).run(manifest("broken.webp"))
    assert outcomes[0].outcome == "blocked"
    assert "unreadable image" in outcomes[0].reason
