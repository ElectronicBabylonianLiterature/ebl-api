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
from ebl.media.application.media_stored import OpenRepresentation
from ebl.media.application.media_tiles import TileSet
from ebl.media.domain import (
    Media,
    MediaChecksum,
    MediaRepresentation,
    MediaRepresentations,
)
from ebl.media.infrastructure.photo_tiles import (
    UnsupportedTileSourceError,
    build_tiles,
    verify_tile_profile,
)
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

        result = build_tiles(io.BytesIO(content), rep, emit)
        info = result.info
        assert expected.size == (info.width, info.height)
        assert actual.tobytes() == expected.tobytes()
        with Image.open(io.BytesIO(result.overview)) as preview:
            assert preview.size == (info.display_width, info.display_height)
            assert preview.info["icc_profile"] == b"test"


def test_tile_profile_boundary_and_permanent_rejection() -> None:
    for extra in (0, 1):
        source = io.BytesIO()
        with Image.new("RGB", (4, 4)) as image:
            image.save(source, "JPEG", icc_profile=b"a" * (1024 * 1024 + extra))
        data = source.getvalue()
        if not extra:
            verify_tile_profile(source, len(data))
        else:
            with pytest.raises(UnsupportedTileSourceError):
                verify_tile_profile(source, len(data))
            checksum = MediaChecksum(value=hashlib.sha256(data).hexdigest())
            rep = MediaRepresentation("image/jpeg", 4, 4, len(data), checksum)
            with pytest.raises(UnsupportedTileSourceError):
                build_tiles(io.BytesIO(data), rep, Mock())
        assert source.tell() == 0


def test_reject_changed_bytes_before_emitting_any_tiles() -> None:
    rep = MediaRepresentation("image/jpeg", 603, 529, 3, MediaChecksum(value="a" * 64))
    emit = Mock()
    with pytest.raises(ValueError, match="checksum"):
        build_tiles(io.BytesIO(b"bad"), rep, emit)
    emit.assert_not_called()


@attr.s(auto_attribs=True, frozen=True)
class DetailRoutes:
    client: testing.TestClient
    service: Mock
    tiles: Mock
    user: Mock
    media: Media

    def show(self, media: Media) -> None:
        self.service.list_stored_fragment_media.return_value = [stored_media(media)]
        self.service.get_stored_fragment_media.return_value = stored_media(media)
        self.service.get_fragment_media.return_value = media


def detail_routes(*, enabled: bool = True) -> DetailRoutes:
    user = Mock()
    user.can_read_fragment.return_value = True
    user.can_read_media.side_effect = Guest().can_read_media

    class Authentication:
        def process_request(self, req: falcon.Request, resp: falcon.Response) -> None:
            req.context["user"] = user

    app = falcon.App(middleware=[Authentication()])
    service = Mock()
    tiles = Mock()
    content = b"original"
    original = MediaRepresentation(
        "image/jpeg",
        6513,
        17568,
        len(content),
        MediaChecksum(value=hashlib.sha256(content).hexdigest()),
    )
    media = photo_media(media_representations=MediaRepresentations(original))
    info = TileSet(6513, 17568, 2, 1898, 5120)
    tiles.available.return_value = {str(media.id): info}
    tiles.tile.return_value = b"tile"
    tiles.overview.return_value = b"display"
    store = Mock()
    store.owned_sources.return_value = {}
    store.open_representation.return_value = OpenRepresentation(
        media.id, original, io.BytesIO(content), len(content)
    )
    runtime = MediaRuntime(service, store, tiles if enabled else None)
    create_media_routes(app, Mock(), runtime)

    def missing(
        req: falcon.Request, resp: falcon.Response, ex: Exception, params: dict
    ) -> None:
        resp.status = falcon.HTTP_404

    app.add_error_handler(MediaNotFoundError, missing)
    routes = DetailRoutes(testing.TestClient(app), service, tiles, user, media)
    routes.show(media)
    return routes


def test_detail_routes_require_fragment_access_and_association() -> None:
    routes = detail_routes()
    media = routes.media
    service = routes.service
    tiles = routes.tiles
    client = routes.client
    result = get(client, "/media?fragment=K.1")
    representations = body(result)["media"][0]["representations"]
    revision = representations["tiles"]["revision"]
    assert revision and revision != hashlib.sha256(b"original").hexdigest()
    assert representations["tiles"] == {
        "revision": revision,
        "width": 6513,
        "height": 17568,
        "maxDivisor": 2,
        "tileSize": 512,
    }
    assert representations["display"]["height"] == 5120
    assert get(client, representations["display"]["url"]).content == b"display"
    url = f"/media/{media.id}/tiles/2/3/1?fragment=K.1"
    result = get(client, url)
    tiles.tile.assert_called_once_with(media, 2, 3, 1)
    assert result.content == b"tile"
    assert result.headers["cache-control"] == "private, no-store"
    assert result.headers["content-type"] == "image/png"
    assert result.headers["vary"] == "Authorization"
    assert get(client, url.replace("/3/", "/-1/")).status_code == 404
    tiles.tile.return_value = None
    assert get(client, url).status_code == 404
    service.get_fragment_media.return_value = None

    tiles.tile.reset_mock()
    assert get(client, url.replace("K.1", "K.2")).status_code == 404
    tiles.tile.assert_not_called()
    restricted = attr.evolve(media, authorized_scopes=(Scope.READ_ARNAUD_MEDIA,))
    routes.show(restricted)
    tiles.reset_mock()
    assert body(get(client, "/media?fragment=K.1"))["media"] == []
    tiles.available.assert_called_once_with(())
    for path in (
        url,
        representations["display"]["url"],
        representations["original"]["url"],
    ):
        assert get(client, path).status_code == 404
        assert get(client, path + "&revision=stale").status_code == 404
    tiles.overview.assert_not_called()
    tiles.tile.assert_not_called()
    service.get_fragment_media.reset_mock()
    routes.user.can_read_fragment.return_value = False
    assert get(client, url).status_code == 403
    assert get(client, url + "&revision=stale").status_code == 403
    service.get_fragment_media.assert_not_called()


def test_disabled_reader_never_advertises_or_serves_tiles() -> None:
    routes = detail_routes(enabled=False)
    result = get(routes.client, "/media?fragment=K.1")
    assert "tiles" not in body(result)["media"][0]["representations"]
    url = f"/media/{routes.media.id}/tiles/1/0/0?fragment=K.1"
    assert get(routes.client, url).status_code == 404


def test_same_size_replacement_invalidates_previous_display_and_tiles() -> None:
    routes = detail_routes()
    client = routes.client

    def revision() -> str:
        result = get(client, "/media?fragment=K.1")
        return body(result)["media"][0]["representations"]["tiles"]["revision"]

    previous = revision()
    original = f"/media/{routes.media.id}/file?fragment=K.1"
    display = f"/media/{routes.media.id}/display?fragment=K.1"
    tile = f"/media/{routes.media.id}/tiles/1/0/0?fragment=K.1"
    assert get(client, f"{original}&revision={previous}").content == b"original"
    assert get(client, f"{display}&revision={previous}").content == b"display"
    assert get(client, f"{tile}&revision={previous}").content == b"tile"
    replacement = attr.evolve(
        routes.media.representations.original, checksum=MediaChecksum(value="b" * 64)
    )
    routes.show(
        attr.evolve(routes.media, representations=MediaRepresentations(replacement))
    )
    routes.tiles.reset_mock()
    for path in (display, tile, original):
        response = get(client, f"{path}&revision={previous}")
        assert response.status_code == 409
        assert response.headers["cache-control"] == "private, no-store"
    routes.tiles.overview.assert_not_called()
    routes.tiles.tile.assert_not_called()
    current = revision()
    assert current != previous
    assert get(client, f"{tile}&revision={current}").content == b"tile"
    assert get(client, f"{display}&revision={current}").content == b"display"
