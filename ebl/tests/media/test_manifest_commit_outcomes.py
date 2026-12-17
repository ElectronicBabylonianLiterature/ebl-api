import io
from pathlib import Path
from typing import Optional

import pytest
from pymongo.errors import OperationFailure, PyMongoError

from ebl.media.application import StoredMedia
from ebl.media.domain import MediaId
from ebl.media.infrastructure import manifest_images
from ebl.media.infrastructure.manifest_images import read_bounded, read_limited
from ebl.media.infrastructure.manifest_outcomes import UncertainCommit
from ebl.tests.media.in_memory_media import (
    InMemoryMediaRepository,
    InMemoryRepresentationStore,
)
from ebl.tests.media.test_manifest_import_safety import (
    importer,
    manifest,
    write_image,
)


class RecordingStream(io.BytesIO):
    def __init__(self, content: bytes) -> None:
        super().__init__(content)
        self.requests: list[int] = []

    def read(self, size: Optional[int] = -1) -> bytes:
        self.requests.append(-1 if size is None else size)
        return super().read(size)


class GrowingStream(RecordingStream):
    def read(self, size: Optional[int] = -1) -> bytes:
        self.requests.append(-1 if size is None else size)
        return b"x" * (size or 0)


@pytest.mark.parametrize(
    "content, limit, expected",
    [
        (b"", 10, b""),
        (b"abc", 10, b"abc"),
        (b"0123456789", 10, b"0123456789"),
        (b"0123456789A", 10, None),
    ],
)
def test_reads_up_to_the_limit_in_chunks(
    monkeypatch: pytest.MonkeyPatch,
    content: bytes,
    limit: int,
    expected: Optional[bytes],
) -> None:
    monkeypatch.setattr(manifest_images, "READ_CHUNK_SIZE", 4)
    stream = RecordingStream(content)
    assert read_limited(stream, limit) == expected
    assert all(0 < size <= 4 for size in stream.requests)


def test_a_small_image_never_reserves_the_whole_limit() -> None:
    stream = RecordingStream(b"tiny")
    assert read_limited(stream, 512 * 1024 * 1024) == b"tiny"
    assert max(stream.requests) == manifest_images.READ_CHUNK_SIZE


def test_a_file_that_keeps_growing_is_cut_off_after_the_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(manifest_images, "READ_CHUNK_SIZE", 4)
    stream = GrowingStream(b"")
    assert read_limited(stream, 10) is None
    assert sum(stream.requests) == 11


def test_read_bounded_reports_oversized_files(tmp_path: Path) -> None:
    path = tmp_path / "large.jpg"
    path.write_bytes(b"x" * 11)
    assert read_bounded(path, 11) == b"x" * 11
    with pytest.raises(ValueError, match="exceeds the file size limit"):
        read_bounded(path, 10)


def unknown_commit_result() -> PyMongoError:
    return OperationFailure(
        "commit outcome unknown",
        details={"errorLabels": ["UnknownTransactionCommitResult"]},
    )


class CommitsLater(InMemoryMediaRepository):
    """The commit is not yet visible when the importer looks it up."""

    def __init__(self, error: PyMongoError) -> None:
        super().__init__()
        self.error = error
        self.pending: Optional[StoredMedia] = None

    def create(self, media: StoredMedia) -> MediaId:
        self.pending = media
        raise self.error

    def settle(self) -> None:
        assert self.pending is not None
        super().create(self.pending)


def test_an_unknown_commit_result_keeps_the_staged_representations(
    tmp_path: Path,
) -> None:
    write_image(tmp_path / "Msk.7222_p23.jpg")
    store = InMemoryRepresentationStore()
    repository = CommitsLater(unknown_commit_result())
    with pytest.raises(UncertainCommit) as raised:
        importer(tmp_path, repository, store).run(manifest(), dry_run=False)
    outcome = raised.value.outcome
    assert outcome.outcome == "uncertain"
    assert "transaction outcome is unknown" in outcome.reason
    assert len(outcome.handles) == 5
    assert store.deleted_handles == []

    repository.settle()
    assert repository.pending is not None
    stored = repository.find_stored_by_id(repository.pending.media.id)
    assert stored is not None
    handles = stored.representations.handles
    assert {handle.value for handle in handles} == set(outcome.handles)
    assert all(store.contains(handle) for handle in handles)


def test_a_definite_failure_still_removes_the_staged_representations(
    tmp_path: Path,
) -> None:
    write_image(tmp_path / "Msk.7222_p23.jpg")
    store = InMemoryRepresentationStore()
    repository = CommitsLater(
        OperationFailure(
            "aborted", details={"errorLabels": ["TransientTransactionError"]}
        )
    )
    with pytest.raises(OperationFailure):
        importer(tmp_path, repository, store).run(manifest(), dry_run=False)
    assert len(store.deleted_handles) == 5
