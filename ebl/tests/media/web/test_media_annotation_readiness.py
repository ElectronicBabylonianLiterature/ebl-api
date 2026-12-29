from io import BytesIO
from typing import Callable
from unittest.mock import Mock, patch

import attr
import pytest
from falcon import testing

from ebl.media.application.media_runtime import MediaRuntime
from ebl.media.application.media_stored import (
    DisplayRepresentationWriteRequest,
    OpenRepresentation,
    StoredMedia,
)
from ebl.media.application.media_tiles import TileSet, revision_for
from ebl.media.domain import MediaRepresentations
from ebl.tests.media.factories import (
    display_representation,
    original_representation,
    photo_media,
    stored_media,
)
from ebl.tests.media.in_memory_representation_store import InMemoryRepresentationStore
from ebl.tests.media.in_memory_media import InMemoryMediaRepository
from ebl.tests.media.representation_helpers import representation_for_content
from ebl.tests.media.web.helpers import body, get


@pytest.mark.parametrize("unowned", [None, "original", "display"])
def test_listing_requires_both_roles_and_never_opens_bytes(
    media_client: testing.TestClient,
    create_media: Callable[..., StoredMedia],
    media_store: InMemoryRepresentationStore,
    unowned: str | None,
):
    stored = create_media()
    if unowned:
        media_store.delete_representation(getattr(stored.representations, unowned))
    with patch.object(media_store, "open_representation", side_effect=AssertionError):
        [photo] = body(get(media_client, "/media?fragment=K.1"))["media"]
        original = photo["representations"]["original"]
        assert original["revision"] == revision_for(stored.media)
        assert original["annotationReady"] is (unowned is None)
        assert "revision" not in photo["representations"]["display"]
        if unowned == "display":
            url = photo["representations"]["display"]["url"]
            assert (
                get(media_client, url + "&revision=" + original["revision"]).status_code
                == 404
            )


def test_photo_without_display_is_not_ready(
    media_client: testing.TestClient, create_media: Callable[..., StoredMedia]
):
    create_media(previews=False)
    [photo] = body(get(media_client, "/media?fragment=K.1"))["media"]
    assert photo["representations"]["original"]["annotationReady"] is False


def test_copy_preserves_gallery_contract(
    media_client: testing.TestClient, create_media: Callable[..., StoredMedia]
):
    create_media(svg=True)
    [copy] = body(get(media_client, "/media?fragment=K.1"))["media"]
    assert set(copy["representations"]["original"]) == {
        "url",
        "width",
        "height",
        "mimeType",
    }


@pytest.mark.parametrize("width", [8000, 8001])
def test_large_photo_requires_published_tiles_even_with_display(width: int):
    original = attr.evolve(original_representation(), width=width, height=5000)
    display = attr.evolve(display_representation(), height=1600)
    representations = MediaRepresentations(original, display=display)
    stored = stored_media(photo_media(media_representations=representations))
    store = Mock()
    runtime = MediaRuntime(Mock(), store, Mock())
    store.is_owned.return_value = True
    store.has_verified_display.return_value = True
    assert runtime.annotation_ready(stored, None) is (width == 8000)
    if width == 8001:
        tiles = TileSet(5000, width, 1, 3200, 5120)
        assert runtime.annotation_ready(stored, tiles)
        assert not runtime.annotation_ready(
            stored, attr.evolve(tiles, display_height=8001)
        )
        assert not runtime.annotation_ready(stored, attr.evolve(tiles, width=123))
        oversized = attr.evolve(original, file_size=512 * 1024 * 1024 + 1)
        photo = photo_media(media_representations=MediaRepresentations(oversized))
        assert not runtime.annotation_ready(stored_media(photo), tiles)
        store.is_owned.return_value = False
        assert not runtime.annotation_ready(stored, tiles)


def test_unrelated_same_size_preview_rejected(
    media_client: testing.TestClient,
    create_media: Callable[..., StoredMedia],
    media_store: InMemoryRepresentationStore,
    media_repository: InMemoryMediaRepository,
):
    stored = create_media()
    media = stored.media
    display = representation_for_content(b"another", original_representation())
    handle = media_store.write_display(
        DisplayRepresentationWriteRequest(media.id, BytesIO(b"another"), display)
    )
    updated = attr.evolve(
        media, representations=attr.evolve(media.representations, display=display)
    )
    media_repository.replace(
        StoredMedia(updated, attr.evolve(stored.representations, display=handle))
    )
    [photo] = body(get(media_client, "/media?fragment=K.1"))["media"]
    assert not photo["representations"]["original"]["annotationReady"]
    url = photo["representations"]["display"]["url"]
    assert get(media_client, url).content == b"another"
    assert (
        get(media_client, url + "&revision=" + revision_for(media)).status_code == 404
    )


def test_revision_bound_copy_display_requires_a_checksum(
    media_client: testing.TestClient,
    create_media: Callable[..., StoredMedia],
    media_store: InMemoryRepresentationStore,
    media_repository: InMemoryMediaRepository,
) -> None:
    item = create_media(svg=True).media
    display = item.representations.display
    assert display is not None
    preview = attr.evolve(display, checksum=None)
    updated = attr.evolve(
        item, representations=attr.evolve(item.representations, display=preview)
    )
    media_repository.replace(stored_media(updated))
    stream = BytesIO(b"preview")
    opened = OpenRepresentation(item.id, preview, stream, preview.file_size)
    with patch.object(media_store, "open_representation", return_value=opened):
        path = f"/media/{item.id}/display?fragment=K.1&revision={revision_for(updated)}"
        assert get(media_client, path).status_code == 409
    assert stream.closed


@pytest.mark.parametrize("role", ["display", "original"])
def test_revision_checked_before_http_success(
    media_client, create_media, media_store, role
):
    stored = create_media()
    handle = getattr(stored.representations, role)
    [photo] = body(get(media_client, "/media?fragment=K.1"))["media"]
    url = (
        photo["representations"][role]["url"]
        + "&revision="
        + revision_for(stored.media)
    )
    assert get(media_client, url).status_code == 200
    length = handle.representation.file_size
    stream = BytesIO(b"x" * length)
    opened = OpenRepresentation(stored.media.id, handle.representation, stream, length)
    with patch.object(media_store, "open_representation", return_value=opened):
        response = get(media_client, url)
    assert response.status_code == 409
    assert stream.closed


@pytest.mark.parametrize("oversize", ["bytes", "edge", "aspect", "overview"])
def test_reject_unsafe_bounds_and_no_stored_fallback(
    media_client, create_media, media_store, media_repository, oversize
):
    stored = create_media()
    original = stored.representations.original.representation
    display = stored.representations.display.representation
    if oversize == "bytes":
        original = attr.evolve(original, file_size=128 * 1024 * 1024 + 1)
    elif oversize == "edge":
        display = attr.evolve(display, width=6000, height=4500)
    elif oversize == "aspect":
        display = attr.evolve(display, width=3000)
    else:
        original = attr.evolve(original, width=8000, height=6000)
    media = attr.evolve(
        stored.media, representations=MediaRepresentations(original, display=display)
    )
    media_repository.replace(stored_media(media))
    with (
        patch.object(media_store, "is_owned", return_value=True),
        patch.object(media_store, "has_verified_display", return_value=True),
        patch.object(media_store, "open_representation", side_effect=AssertionError),
    ):
        [photo] = body(get(media_client, "/media?fragment=K.1"))["media"]
        assert not photo["representations"]["original"]["annotationReady"]
        url = photo["representations"]["display"]["url"]
        assert (
            get(media_client, url + "&revision=" + revision_for(media)).status_code
            == 404
        )
