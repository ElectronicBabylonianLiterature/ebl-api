from pathlib import Path

import pytest
from PIL import Image

from ebl.media.infrastructure import manifest_images
from ebl.tests.media.test_manifest_import_safety import (
    importer,
    manifest,
    write_animation,
)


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
