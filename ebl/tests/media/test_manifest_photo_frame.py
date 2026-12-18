from pathlib import Path

import pytest
from PIL import Image

from ebl.media.infrastructure.manifest_outcomes import ManifestBlocked, summary
from ebl.tests.media.in_memory_media import InMemoryRepresentationStore
from ebl.tests.media.test_manifest_import_safety import (
    importer,
    item,
    manifest,
    write_animation,
    write_image,
)


@pytest.mark.parametrize(
    "filename,reason",
    [("animated.webp", "single photo frame"), ("invalid.jpg", "orientation")],
)
def test_invalid_photo_blocks_whole_manifest_before_staging(
    tmp_path: Path, filename: str, reason: str
) -> None:
    write_image(tmp_path / "valid.jpg")
    if filename == "animated.webp":
        write_animation(tmp_path / filename, frames=2)
    else:
        exif = Image.Exif()
        exif[274] = 9
        with Image.new("RGB", (20, 10)) as image:
            image.save(tmp_path / filename, exif=exif)
    store = InMemoryRepresentationStore()
    run = importer(tmp_path, store=store)
    batch = manifest("valid.jpg", {**item(filename, "invalid"), "type": "PHOTO"})
    outcomes = run.run(batch)
    assert summary(outcomes) == {"would-create": 1, "blocked": 1}
    assert reason in outcomes[1].reason
    with pytest.raises(ManifestBlocked):
        run.run(batch, dry_run=False)
    assert store.written_originals == []
    assert summary(run.run(manifest(filename), dry_run=False)) == {"created": 1}


def test_rotated_single_frame_photo_is_accepted(tmp_path: Path) -> None:
    write_image(tmp_path / "valid.jpg")
    exif = Image.Exif()
    exif[274] = 6
    with Image.new("RGB", (20, 10)) as image:
        image.save(tmp_path / "rotated.jpg", exif=exif)
    batch = manifest("valid.jpg", {**item("rotated.jpg", "rotated"), "type": "PHOTO"})
    assert summary(importer(tmp_path).run(batch, dry_run=False)) == {"created": 2}
