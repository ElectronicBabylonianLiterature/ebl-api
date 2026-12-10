import io

import pytest
from PIL import Image

from ebl.media.application.backfill_plan import ExifCreditEncoding
from ebl.media.infrastructure.backfill_jpeg import inspect_jpeg
from ebl.media.infrastructure.backfill_jpeg_segments import exif_evidence


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("René Müller".encode("utf-8"), "René Müller"),
        ("Šárka Ḫālid".encode("utf-8").decode("latin-1"), "Šárka Ḫālid"),
        (b"Andr\xe9", "André"),
        ("André", "André"),
        ("Šárka Ḫālid", "Šárka Ḫālid"),
        (b"\xff", "ÿ"),
        (b"  Photographer\x00", "Photographer"),
    ],
)
def test_exif_credit_decoding(value: str | bytes, expected: str) -> None:
    exif = Image.Exif()
    exif[315] = value
    exif[33432] = value
    assert exif_evidence(exif, ExifCreditEncoding.UTF8) == {
        "Artist": expected,
        "Copyright": expected,
    }


def test_ambiguous_credit_is_preserved_in_default_mode() -> None:
    exif = Image.Exif()
    exif[315] = b"Studio \xc2\xa9"
    exif[33432] = "Studio Â©"
    assert exif_evidence(exif) == {"Artist": "Studio Â©", "Copyright": "Studio Â©"}


def test_empty_or_non_text_exif_credits_are_ignored() -> None:
    exif = Image.Exif()
    exif[315] = b" \x00\t"
    exif[33432] = 10
    assert exif_evidence(exif) == {}


@pytest.mark.parametrize(
    ("artist", "copyright", "encoding"),
    [
        ("René Müller", "© Šárka Ḫālid", "utf-8"),
        ("André Müller", "© Musée", "latin-1"),
        ("Photographer", "Museum credit", "ascii"),
    ],
)
def test_jpeg_attribution_preserves_encoded_credits(
    artist: str, copyright: str, encoding: str
) -> None:
    exif = Image.Exif()
    exif[315] = artist.encode(encoding)
    exif[33432] = copyright.encode(encoding)
    with io.BytesIO() as content:
        with Image.new("RGB", (16, 12)) as image:
            image.save(content, format="JPEG", exif=exif.tobytes())
        expected = {"Artist": artist, "Copyright": copyright}
        assert inspect_jpeg(
            content, len(content.getvalue()), ExifCreditEncoding.UTF8
        ) == (
            16,
            12,
            expected,
        )
        with Image.open(content) as image:
            assert exif_evidence(image.getexif(), ExifCreditEncoding.UTF8) == expected
