import hashlib
import io
from unittest.mock import Mock

import attr
import falcon
import pytest
from falcon import testing
from PIL import Image, ImageOps

from ebl.common.domain.scopes import Scope
from ebl.media.application.media_errors import MediaNotFoundError
from ebl.media.application.media_runtime import MediaRuntime
from ebl.media.application.media_tiles import TileSet
from ebl.media.domain import MediaChecksum, MediaRepresentation, MediaRepresentations
from ebl.media.infrastructure.photo_tiles import build_tiles
from ebl.media.web.bootstrap import create_media_routes
from ebl.tests.media.factories import photo_media, stored_media
from ebl.tests.media.web.helpers import body, get
from ebl.users.domain.user import Guest


@pytest.mark.parametrize("orientation", range(1, 9))
def test_native_tiles_reassemble_the_oriented_jpeg(orientation: int) -> None:
    exif = Image.Exif()
    exif[274] = orientation
    data = io.BytesIO()
    with Image.new("RGB", (603, 529), "navy") as source:
        with Image.new("RGB", (221, 495), "red") as patch:
            source.paste(patch, (1, 23))
        source.save(data, "JPEG", exif=exif, icc_profile=b"test")
    content = data.getvalue()
    rep = MediaRepresentation(
        "image/jpeg",
        603,
        529,
        len(content),
        MediaChecksum(value=hashlib.sha256(content).hexdigest()),
    )
    with (
        Image.open(io.BytesIO(content)) as jpeg,
        ImageOps.exif_transpose(jpeg) as expected,
        Image.new("RGB", expected.size) as actual,
    ):

        def emit(divisor: int, x: int, y: int, png: bytes) -> None:
            assert divisor == 1
            with Image.open(io.BytesIO(png)) as tile:
                assert tile.info["icc_profile"] == b"test"
                actual.paste(tile, (512 * x, 512 * y))

        info, overview = build_tiles(io.BytesIO(content), rep, emit)
        assert expected.size == (info.width, info.height)
        assert actual.tobytes() == expected.tobytes()
        with Image.open(io.BytesIO(overview)) as preview:
            assert preview.size == (info.display_width, info.display_height)
            assert preview.info["icc_profile"] == b"test"


def test_reject_changed_bytes_before_emitting_any_tiles() -> None:
    rep = MediaRepresentation("image/jpeg", 603, 529, 3, MediaChecksum(value="a" * 64))
    emit = Mock()
    with pytest.raises(ValueError, match="checksum"):
        build_tiles(io.BytesIO(b"bad"), rep, emit)
    emit.assert_not_called()


def test_detail_routes_require_fragment_access_and_association() -> None:
    user = Mock()
    user.can_read_fragment.return_value = True
    user.can_read_media.side_effect = Guest().can_read_media

    class Authentication:
        def process_request(self, req: falcon.Request, resp: falcon.Response) -> None:
            req.context["user"] = user

    app = falcon.App(middleware=[Authentication()])
    service = Mock()
    tiles = Mock()
    rep = MediaRepresentation(
        "image/jpeg", 6513, 17568, 60000000, MediaChecksum(value="a" * 64)
    )
    media = photo_media(media_representations=MediaRepresentations(rep))
    service.list_fragment_media.return_value = [media]
    service.get_stored_fragment_media.return_value = stored_media(media)
    service.get_fragment_media.return_value = media
    info = TileSet(6513, 17568, 2, 1898, 5120)
    tiles.available.return_value = {str(media.id): info}
    tiles.tile.return_value = b"tile"
    tiles.overview.return_value = b"display"
    create_media_routes(app, Mock(), MediaRuntime(service, Mock(), tiles))
    client = testing.TestClient(app)
    result = get(client, "/media?fragment=K.1")
    representations = body(result)["media"][0]["representations"]
    assert representations["tiles"] == {
        "width": 6513,
        "height": 17568,
        "maxDivisor": 2,
        "tileSize": 512,
    }
    assert representations["display"]["height"] == 5120
    assert get(client, representations["display"]["url"]).content == b"display"
    url = f"/media/{media.id}/tiles/1/1/0?fragment=K.1"
    result = get(client, url)
    tiles.tile.assert_called_once_with(media, 1, 1, 0)
    assert result.content == b"tile"
    assert result.headers["cache-control"] == "private, no-store"
    assert result.headers["content-type"] == "image/png"
    assert result.headers["vary"] == "Authorization"
    assert get(client, url.replace("/1/1/", "/1/-1/")).status_code == 404
    tiles.tile.return_value = None
    assert get(client, url).status_code == 404
    service.get_fragment_media.return_value = None

    def missing(
        req: falcon.Request, resp: falcon.Response, ex: Exception, params: dict
    ) -> None:
        resp.status = falcon.HTTP_404

    app.add_error_handler(MediaNotFoundError, missing)
    tiles.tile.reset_mock()
    assert get(client, url.replace("K.1", "K.2")).status_code == 404
    tiles.tile.assert_not_called()
    restricted = attr.evolve(media, authorized_scopes=(Scope.READ_ARNAUD_MEDIA,))
    service.list_fragment_media.return_value = [restricted]
    service.get_stored_fragment_media.return_value = stored_media(restricted)
    service.get_fragment_media.return_value = restricted
    tiles.reset_mock()
    assert body(get(client, "/media?fragment=K.1"))["media"] == []
    tiles.available.assert_called_once_with(())
    for path in (
        url,
        representations["display"]["url"],
        representations["original"]["url"],
    ):
        assert get(client, path).status_code == 404
    tiles.overview.assert_not_called()
    tiles.tile.assert_not_called()
    service.get_fragment_media.reset_mock()
    user.can_read_fragment.return_value = False
    assert get(client, url).status_code == 403
    service.get_fragment_media.assert_not_called()
