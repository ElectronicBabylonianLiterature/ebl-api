import io

import attr
import pytest
from PIL import Image, JpegImagePlugin

from ebl.media.application.backfill_plan import SourceRejected
from ebl.media.infrastructure.institutional_photo_previews import scaled_jpeg_display
from ebl.tests.media.infrastructure.persistence_helpers import image_representation


def jpeg(progressive: bool = False, size: tuple[int, int] = (8, 6)) -> bytes:
    with io.BytesIO() as content, Image.new("RGB", size, "red") as image:
        image.save(content, "JPEG", progressive=progressive)
        return content.getvalue()


def test_baseline_preview_decodes_only_at_the_reduced_scale(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data = jpeg()
    native_load = JpegImagePlugin.JpegImageFile.load

    def bounded_load(source: JpegImagePlugin.JpegImageFile) -> object:
        assert source.size == (4, 3)
        return native_load(source)

    with monkeypatch.context() as patch:
        patch.setattr(JpegImagePlugin.JpegImageFile, "load", bounded_load)
        preview = scaled_jpeg_display(
            io.BytesIO(data), image_representation(data, "image/jpeg"), 10, 12
        )
    assert preview is not None
    with Image.open(io.BytesIO(preview)) as output:
        assert output.size == (4, 3)


@pytest.mark.parametrize(
    "cause", ["progressive", "mime", "budget", "draft-refused", "pillow-hard-limit"]
)
def test_preview_is_deferred_without_loading(
    cause: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = jpeg(
        progressive=cause == "progressive",
        size=(16, 12) if cause == "budget" else (8, 6),
    )
    original = image_representation(data, "image/jpeg")
    limit = 12
    if cause == "mime":
        original = attr.evolve(original, mime_type="image/png")
    elif cause == "budget":
        original = attr.evolve(original, width=16, height=12)
        limit = 1
    elif cause == "draft-refused":
        monkeypatch.setattr(JpegImagePlugin.JpegImageFile, "draft", lambda *_: None)
    elif cause == "pillow-hard-limit":
        monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 20)
    monkeypatch.setattr(
        JpegImagePlugin.JpegImageFile, "load", lambda *_: pytest.fail("unbounded load")
    )
    stream = io.BytesIO(data)
    assert scaled_jpeg_display(stream, original, 10, limit) is None
    assert stream.tell() == 0


def test_decode_error_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    def bad_image(*args: object, **kwargs: object) -> None:
        raise OSError("broken decoder")

    data = jpeg()
    monkeypatch.setattr(Image, "open", bad_image)
    stream = io.BytesIO(data)
    with pytest.raises(SourceRejected, match="preview-decode-failed"):
        scaled_jpeg_display(stream, image_representation(data, "image/jpeg"), 10, 12)
    assert stream.tell() == 0


def test_decoder_dimensions_must_match_structural_header(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data = jpeg()
    monkeypatch.setattr(Image, "open", lambda *_, **_options: Image.new("RGB", (1, 1)))
    with pytest.raises(SourceRejected, match="preview-decode-failed"):
        scaled_jpeg_display(
            io.BytesIO(data), image_representation(data, "image/jpeg"), 10, 12
        )
