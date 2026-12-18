from pathlib import Path
from unittest.mock import patch

import pytest
from PIL import Image

from ebl.fragmentarium.application import annotation_raster
from ebl.fragmentarium.application.annotation_pixels import CropOutputLimit


def test_interleaved_crops_decode_once_per_tile_and_keep_input_indices(
    tmp_path: Path,
) -> None:
    step = 64
    width, height = 8 * step, 5 * step
    positions = [(x, y) for y in range(5) for x in range(8)]
    for x, y in positions:
        with Image.new("RGB", (step, step), (x, y, 0)) as tile:
            with Image.new("RGB", (32, 64), (x, y, 1)) as right:
                tile.paste(right, (32, 0))
            tile.save(tmp_path / f"{x}-{y}", "PNG")

    requests = [(x, y, side) for side in (0, 1) for x, y in positions]
    geometry = [
        (
            (x * step + side * 32) / width * 100,
            y * step / height * 100,
            16 / width * 100,
            16 / height * 100,
        )
        for x, y, side in requests
    ]
    job = {"width": width, "height": height, "tileSize": step, "geometry": geometry}
    with patch.object(
        annotation_raster, "decode", wraps=annotation_raster.decode
    ) as read:
        annotation_raster.run(tmp_path, job)
    assert read.call_count == len(positions)
    for index, color in enumerate(requests):
        with Image.open(tmp_path / f"{index}.png") as crop:
            assert crop.size == (16, 16)
            assert crop.getpixel((0, 0)) == color


def test_non_tiled_crops_keep_input_order_and_enforce_output_limit(tmp_path: Path):
    with Image.new("RGB", (20, 10), "navy") as image:
        with Image.new("RGB", (10, 10), "red") as right:
            image.paste(right, (10, 0))
        image.save(tmp_path / "source", "PNG")
    job = {
        "width": 20,
        "height": 10,
        "mime": "image/png",
        "overview": False,
        "geometry": [(50, 0, 50, 100), (0, 0, 50, 100)],
    }
    annotation_raster.run(tmp_path, job)
    with Image.open(tmp_path / "0.png") as first:
        assert first.getpixel((0, 0)) == (255, 0, 0)
    with Image.open(tmp_path / "1.png") as second:
        assert second.getpixel((0, 0)) == (0, 0, 128)
    with (
        patch.object(
            annotation_raster, "MAX_OUTPUT_BYTES", (tmp_path / "0.png").stat().st_size
        ),
        pytest.raises(CropOutputLimit),
    ):
        annotation_raster.run(tmp_path, job)
