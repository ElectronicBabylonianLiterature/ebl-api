import base64
from hashlib import sha256
from io import BytesIO
from unittest.mock import Mock, patch

import pytest
from PIL import Image, ImageOps

from ebl.ebl_ai_client import EblAiClient
from ebl.errors import ConflictError, DataError
from ebl.fragmentarium.application.annotation_images import AnnotationImages
from ebl.fragmentarium.domain.annotation import (
    Annotation,
    BoundingBoxPrediction,
    Geometry,
)
from ebl.media.application.media_runtime import MediaRuntime
from ebl.media.application.media_stored import StoredMedia
from ebl.media.application.media_tiles import TileSet
from ebl.media.domain import MediaRepresentation, MediaRepresentations
from ebl.media.infrastructure.media_documents import stored_document
from ebl.media.infrastructure.mongo_media_tiles import MongoMediaTiles, cache_key
from ebl.media.infrastructure.photo_tiles import build_tiles
from ebl.media.infrastructure.tile_integrity import MongoPinnedTiles
from ebl.media.infrastructure.tile_publication import TilePublication
from ebl.tests.media.factories import checksum, photo_media, stored_media
from ebl.transliteration.domain.museum_number import MuseumNumber

NUMBER = MuseumNumber.of("K.1")


def prepare(
    database, rep: MediaRepresentation
) -> tuple[StoredMedia, TilePublication, AnnotationImages]:
    stored = stored_media(photo_media(media_representations=MediaRepresentations(rep)))
    database["media"].insert_one(stored_document(stored))
    key = cache_key(stored.media)
    assert key
    publication = TilePublication(database, stored, key)
    publication.start()
    store = Mock()
    store.is_owned.return_value = True
    store.open_representation.side_effect = AssertionError("Original must not be read")
    images = AnnotationImages(
        MediaRuntime(Mock(), store, MongoMediaTiles(database)),
        EblAiClient("http://mock"),
    )
    return stored, publication, images


def test_native_seam_partial_edge_and_overview_projection(media_database) -> None:
    exif = Image.Exif()
    exif[274] = 6
    with Image.new("RGB", (8001, 5001), "navy") as image, BytesIO() as data:
        with Image.new("RGB", (40, 70), "red") as seam:
            image.paste(seam, (490, 4490))
        with Image.new("RGB", (31, 17), "green") as edge:
            image.paste(edge, (7970, 0))
        image.save(data, "JPEG", exif=exif)
        source = data.getvalue()
    rep = MediaRepresentation(
        "image/jpeg",
        8001,
        5001,
        len(source),
        checksum(value=sha256(source).hexdigest()),
    )
    stored, publication, images = prepare(media_database, rep)
    result = build_tiles(
        BytesIO(source),
        rep,
        lambda d, x, y, tile: publication.write(f"{d}:{x}:{y}", tile),
    )
    publication.publish(result.info, result.overview)
    boxes = [(480, 490, 539, 540), (4960, 7950, 5001, 8001), (500, 500, 520, 525)]
    annotations = [
        Annotation.from_prediction(
            Geometry(
                x / 5001 * 100,
                y / 8001 * 100,
                (r - x) / 5001 * 100,
                (b - y) / 8001 * 100,
            )
        )
        for x, y, r, b in boxes
    ]
    outputs = images.crops(stored, annotations)
    with Image.open(BytesIO(source)) as raw, ImageOps.exif_transpose(raw) as reference:
        assert len(outputs) == len(boxes)
        for index, output in enumerate(outputs):
            with Image.open(BytesIO(base64.b64decode(output))) as actual:
                assert actual.format == "PNG"
                assert actual.tobytes() == reference.crop(boxes[index]).tobytes()

    with patch.object(
        EblAiClient,
        "_request_generate_annotations",
        return_value=[BoundingBoxPrediction(20, 30, 8, 18, 0.9)],
    ) as detect:
        (prediction,) = images.generate(NUMBER, stored).annotations
    with Image.open(BytesIO(detect.call_args.args[0])) as sent:
        assert sent.height == 2560
        assert sent.width == 1600
        assert prediction.geometry == Geometry(
            20 / sent.width * 100,
            30 / sent.height * 100,
            8 / sent.width * 100,
            18 / sent.height * 100,
        )
    for count, side, limit in ((1, 600, "2.5 MP"), (34, 320, "32 MP")):
        with (
            patch.object(
                EblAiClient,
                "_request_generate_annotations",
                return_value=[BoundingBoxPrediction(0, 0, side, side, 0.9)] * count,
            ),
            pytest.raises(DataError, match=limit),
        ):
            images.generate(NUMBER, stored)
    with (
        patch(
            "ebl.fragmentarium.application.annotation_pixels.MAX_TILE_PIXELS", 512**2
        ),
        patch.object(
            EblAiClient,
            "_request_generate_annotations",
            return_value=[BoundingBoxPrediction(x, 0, 5, 5, 0.9) for x in (0, 1000)],
        ),
        pytest.raises(DataError, match="Too many native photo tiles"),
    ):
        images.generate(NUMBER, stored)

    pinned = MongoMediaTiles(media_database).pin(stored.media)
    expected_bytes = sum(len(pinned.native(x, 0)) for x in (0, 1))
    with (
        patch.object(
            EblAiClient,
            "_request_generate_annotations",
            return_value=[BoundingBoxPrediction(x, 0, 5, 5, 0.9) for x in (0, 10, 200)],
        ),
        patch.object(MongoPinnedTiles, "native_tiles", side_effect=AssertionError),
        patch.object(MongoPinnedTiles, "native", side_effect=AssertionError),
    ):
        limit = "ebl.fragmentarium.application.annotation_pixels.MAX_TILE_BYTES"
        with patch(limit, expected_bytes):
            predictions = images.generate(NUMBER, stored).annotations
            assert len(predictions) == 3  # First two share a tile.
        with (
            patch(limit, expected_bytes - 1),
            pytest.raises(DataError, match="byte limit"),
        ):
            images.generate(NUMBER, stored)
    with (
        patch(limit, expected_bytes - 1),
        pytest.raises(ValueError, match="byte limit"),
    ):
        images.crops(stored, predictions)

    original_sizes = MongoPinnedTiles.native_sizes

    def replace_after_sizes(reader, positions):
        yield from original_sizes(reader, positions)
        publication.collection.delete_one({"_id": publication.version.key})

    with (
        patch.object(
            EblAiClient,
            "_request_generate_annotations",
            return_value=[BoundingBoxPrediction(0, 0, 5, 5, 0.9)],
        ),
        patch.object(MongoPinnedTiles, "native_sizes", replace_after_sizes),
        pytest.raises(ConflictError, match="changed"),
    ):
        images.generate(NUMBER, stored)


@pytest.mark.parametrize(
    "failure",
    [
        "missing",
        "corrupt",
        "size",
        "format",
        "generation",
        "manifest",
        "unpublished",
        "stale",
        "overview",
    ],
)
def test_failed_native_publication_rejects_operation(
    media_database, failure: str
) -> None:
    rep = MediaRepresentation("image/jpeg", 8001, 5001, 4000, checksum())
    stored, publication, images = prepare(media_database, rep)
    info = TileSet(8001, 5001, 1, 4001, 2501)
    with (
        Image.new("RGB", (510 if failure == "size" else 512, 512)) as image,
        BytesIO() as data,
    ):
        image.save(data, "JPEG" if failure == "format" else "PNG")
        tile = data.getvalue()
    for x in range(16):
        for y in range(10):
            publication.write(f"1:{x}:{y}", tile)
    if failure != "unpublished":
        publication.publish(info, b"invalid")
    collection = publication.collection
    key = publication.version.key
    query = {"_id": f"{publication.version.prefix}:1:0:0"}
    if failure == "missing":
        collection.delete_one(query)
    if failure == "corrupt":
        collection.update_one(query, {"$set": {"image": tile + b"bad"}})
        assert not TilePublication(media_database, stored, key).already_published()
    if failure == "generation":
        collection.update_one(query, {"$set": {"generation": "other"}})
    if failure == "manifest":
        collection.update_one({"_id": key}, {"$unset": {"hashes.1:15:9": ""}})
    box = Annotation.from_prediction(Geometry(1, 1, 1, 1))
    if failure == "stale":
        native = MongoPinnedTiles.native_tiles

        def replace(pinned, positions):
            yield from native(pinned, positions)
            collection.update_one({"_id": key}, {"$set": {"generation": "new"}})

        with (
            patch.object(MongoPinnedTiles, "native_tiles", replace),
            pytest.raises(ConflictError, match="changed"),
        ):
            images.crops(stored, [box])
    elif failure == "overview":
        with (
            pytest.raises(DataError),
            patch.object(EblAiClient, "generate_annotations") as detect,
        ):
            images.generate(NUMBER, stored)
        detect.assert_not_called()
    else:
        with pytest.raises(ValueError):
            images.crops(stored, [box])
