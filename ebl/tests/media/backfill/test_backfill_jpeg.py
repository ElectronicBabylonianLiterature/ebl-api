import io
from collections.abc import Callable

import attr
import pytest
from PIL import Image

from ebl.media.application.backfill_plan import (
    BackfillPolicy,
    ExifCreditEncoding,
    SourceRejected,
)
from ebl.media.application.media_requests import BackfillRequest
from ebl.media.infrastructure import backfill_previews
from ebl.media.infrastructure.backfill_candidates import candidate_media
from ebl.media.infrastructure.backfill_images import inspect_image
from ebl.media.infrastructure.backfill_jpeg import inspect_jpeg
from ebl.tests.media.backfill.conftest import image_bytes


def test_structural_jpeg_verification_preserves_global_pixel_limit() -> None:
    content = bytearray(image_bytes())
    position = content.index(b"\xff\xc0")
    dimension_offset = position + 5
    dimension_end = dimension_offset + 4
    content[dimension_offset:dimension_end] = b"\x75\x30\x75\x30"
    original_limit = Image.MAX_IMAGE_PIXELS
    representation, _evidence = inspect_image(
        io.BytesIO(bytes(content)), len(content), BackfillPolicy()
    )
    assert representation.width == representation.height == 30_000
    assert Image.MAX_IMAGE_PIXELS == original_limit


def test_embedded_eoi_is_not_main_image_eoi() -> None:
    source = image_bytes()[:-2]
    embedded = source[:2] + b"\xff\xe2\x00\x04\xff\xd9" + source[2:]
    with pytest.raises(SourceRejected, match="malformed"):
        inspect_jpeg(io.BytesIO(embedded), len(embedded))


def test_trailing_bytes_after_main_eoi_are_preserved() -> None:
    source = image_bytes() + b"trailing metadata"
    assert inspect_jpeg(io.BytesIO(source), len(source))[:2] == (16, 12)


def test_large_jpeg_is_imported_with_deferred_previews(
    legacy_photo: Callable, migration_factory: Callable
) -> None:
    content = io.BytesIO()
    Image.new("RGB", (16, 12), "red").save(content, "JPEG", progressive=True)
    legacy_photo(content=content.getvalue())
    migration = migration_factory(BackfillPolicy(generate_previews=True, max_pixels=10))
    candidate = tuple(migration.plan_batch(BackfillRequest()))[0]
    assert candidate.outcome == "candidate"
    assert candidate.reason == "preview-deferred-pixel-limit"
    applied = migration.apply(candidate)
    assert applied.outcome == "created"


@pytest.mark.parametrize("previously_deferred", [False, True])
def test_large_baseline_backfill_uses_scaled_previews(
    legacy_photo: Callable, migration_factory: Callable, previously_deferred: bool
) -> None:
    exif = Image.Exif()
    exif[315] = "René Müller".encode("utf-8")
    legacy_photo(content=image_bytes(exif=exif.tobytes()))
    migration = migration_factory(
        BackfillPolicy(
            generate_previews=True,
            max_pixels=10,
            exif_credit_encoding=ExifCreditEncoding.UTF8,
        )
    )
    candidate = tuple(migration.plan_batch(BackfillRequest()))[0]
    assert candidate.reason is None
    if previously_deferred:
        candidate = attr.evolve(candidate, reason="preview-deferred-pixel-limit")
    assert migration.apply(candidate).outcome == "created"
    stored = migration.repository.find_by_id(candidate_media(candidate).id)
    assert stored is not None
    assert stored.attribution == "Artist: René Müller"
    if previously_deferred:
        assert stored.representations.display is None
    else:
        display = stored.representations.display
        assert display is not None
        assert (display.width, display.height) == (2, 2)
        assert len(stored.representations.thumbnails) == 3


def test_attribution_is_mapped_by_default(
    legacy_photo: Callable, migration_factory: Callable
) -> None:
    exif = Image.Exif()
    exif[315] = "Photographer"
    exif[33432] = "Museum credit"
    legacy_photo(content=image_bytes(exif=exif.tobytes()))
    candidate = tuple(migration_factory().plan_batch(BackfillRequest()))[0]
    assert candidate.attribution == "Artist: Photographer\nCopyright: Museum credit"
    assert candidate.attribution_evidence == {
        "Artist": "Photographer",
        "Copyright": "Museum credit",
    }


def test_backfill_does_not_publish_when_preview_generation_is_deferred(
    legacy_photo: Callable,
    migration_factory: Callable,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    legacy_photo()
    migration = migration_factory(BackfillPolicy(generate_previews=True, max_pixels=10))
    candidate = tuple(migration.plan_batch(BackfillRequest()))[0]
    assert candidate.reason is None

    monkeypatch.setattr(backfill_previews, "display_bytes", lambda *_args: None)
    applied = migration.apply(candidate)

    assert applied.outcome == "conflicting"
    assert applied.reason == "preview-deferred-pixel-limit"
    assert migration.repository.find_by_id(candidate_media(candidate).id) is None
