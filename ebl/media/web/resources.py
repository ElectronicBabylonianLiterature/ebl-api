from contextlib import closing
from typing import Optional, cast

import falcon

from ebl.errors import DataError, Defect
from ebl.fragmentarium.application.fragment_repository import FragmentRepository
from ebl.fragmentarium.web.dtos import parse_museum_number
from ebl.media.application.media_access import can_read
from ebl.media.application.media_dtos import FragmentMediaResponseDto
from ebl.media.application.media_errors import (
    MediaNotFoundError,
    MediaRepresentationNotFoundError,
)
from ebl.media.application.media_integrity import checked_copy
from ebl.media.application.media_runtime import MAX_DISPLAY_BYTES, MediaRuntime
from ebl.media.application.media_schemas import FragmentMediaResponseDtoSchema
from ebl.media.application.media_storage_identity import StoredRepresentationHandle
from ebl.media.application.media_stored import StoredMedia
from ebl.media.application.media_tiles import revision_for
from ebl.media.domain import Media, MediaId, MediaType, ThumbnailSize
from ebl.media.domain.mime import is_svg_mime_type
from ebl.transliteration.domain.museum_number import MuseumNumber
from ebl.users.domain.user import User


def _private_response(response: falcon.Response) -> None:
    response.set_header("Cache-Control", "private, no-store")
    response.set_header("Vary", "Authorization")
    response.set_header("X-Content-Type-Options", "nosniff")


def _media_id(value: str) -> MediaId:
    try:
        return MediaId(value)
    except ValueError as error:
        raise DataError("Invalid media identifier.") from error


def _check_revision(request: falcon.Request, media: Media) -> None:
    revision = request.params.get("revision")
    if revision is not None and revision != revision_for(media):
        raise falcon.HTTPConflict(description="Photo changed. Refresh the gallery.")


def _tile_coordinate(value: str) -> int:
    if not (0 < len(value) <= 3 and value.isascii() and value.isdecimal()):
        raise falcon.HTTPNotFound()
    return int(value)


def _representation_handle(
    stored: StoredMedia, representation: str, size: Optional[str]
) -> StoredRepresentationHandle:
    if representation == "file":
        return stored.representations.original
    if representation == "display":
        handle = stored.representations.display
    else:
        try:
            thumbnail_size = ThumbnailSize(size)
        except ValueError as error:
            raise DataError("Invalid thumbnail size.") from error
        handle = stored.representations.thumbnail(thumbnail_size)
    if handle is None:
        raise MediaRepresentationNotFoundError(stored.media.id, representation)
    return handle


class MediaResource:
    def __init__(self, fragments: FragmentRepository, runtime: MediaRuntime) -> None:
        self._fragments = fragments
        self._runtime = runtime

    def _authorized_fragment(self, request: falcon.Request) -> MuseumNumber:
        value = request.get_param("fragment", required=True)
        if not isinstance(value, str) or not isinstance(
            request.params["fragment"], str
        ):
            raise DataError("A single fragment identifier is required.")
        number = parse_museum_number(value)
        scopes = self._fragments.query_read_scopes(number)
        user = cast(User, request.context["user"])
        if not user.can_read_fragment(scopes):
            raise falcon.HTTPForbidden()
        return number

    def on_get(self, req: falcon.Request, resp: falcon.Response) -> None:
        _private_response(resp)
        number = self._authorized_fragment(req)
        user = cast(User, req.context["user"])
        stored = tuple(
            entry
            for entry in self._runtime.service.list_stored_fragment_media(number)
            if can_read(user, entry.media)
        )
        media = tuple(entry.media for entry in stored)
        tiles = self._runtime.tiles.available(media) if self._runtime.tiles else {}
        ready = self._runtime.annotation_ready_ids(stored, tiles)
        resp.media = FragmentMediaResponseDtoSchema().dump(
            FragmentMediaResponseDto.of(number, media, tiles, ready)
        )

    def on_get_binary(
        self,
        req: falcon.Request,
        resp: falcon.Response,
        media_id: str,
        representation: str,
        size: Optional[str] = None,
    ) -> None:
        _private_response(resp)
        if representation not in {"file", "display", "thumbnail"}:
            raise falcon.HTTPNotFound()
        number = self._authorized_fragment(req)
        identifier = _media_id(media_id)
        stored = self._runtime.service.get_stored_fragment_media(number, identifier)
        if stored is None or not can_read(
            cast(User, req.context["user"]), stored.media
        ):
            raise MediaNotFoundError(identifier)
        if representation in {"file", "display"}:
            _check_revision(req, stored.media)
        revision_bound = "revision" in req.params and representation in {
            "file",
            "display",
        }
        if representation == "display":
            tiles = self._runtime.tiles
            overview = tiles.overview(stored.media) if tiles else None
            if overview:
                resp.content_type = "image/jpeg"
                resp.data = overview
                return
            if (
                revision_bound
                and stored.media.type is MediaType.PHOTO
                and not self._runtime.annotation_ready(stored, None)
            ):
                raise MediaRepresentationNotFoundError(identifier, representation)
        if (
            representation == "thumbnail"
            and size == ThumbnailSize.SMALL.value
            and not stored.representations.thumbnail(ThumbnailSize.SMALL)
            and self._runtime.tiles
        ):
            thumbnail = self._runtime.tiles.thumbnail(stored.media)
            if thumbnail:
                resp.content_type = "image/jpeg"
                resp.data = thumbnail
                return
        handle = _representation_handle(stored, representation, size)
        self._serve(resp, identifier, handle, representation, revision_bound)

    def _serve(
        self,
        resp: falcon.Response,
        identifier: MediaId,
        handle: StoredRepresentationHandle,
        representation: str,
        revision_bound: bool,
    ) -> None:
        opened = self._runtime.store.open_representation(handle)
        if (
            opened.media_id != identifier
            or opened.representation != handle.representation
        ):
            opened.content.close()
            raise Defect("Invalid stored media representation.")
        content = opened.content
        if revision_bound:
            limit = (
                MAX_DISPLAY_BYTES if representation == "display" else 512 * 1024 * 1024
            )
            with closing(content) as stream:
                try:
                    if not opened.representation.checksum:
                        raise ValueError("Missing checksum.")
                    content = checked_copy(stream, opened.representation, limit)
                except ValueError as error:
                    raise falcon.HTTPConflict(
                        description="Photo verification failed. Reprocess the media."
                    ) from error
        resp.content_type = opened.representation.mime_type
        resp.content_length = opened.length
        if is_svg_mime_type(opened.representation.mime_type):
            resp.downloadable_as = f"{identifier}.svg"
            resp.set_header("Content-Security-Policy", "sandbox; default-src 'none'")
        resp.stream = content

    def on_get_thumbnail(
        self,
        req: falcon.Request,
        resp: falcon.Response,
        media_id: str,
        size: str,
    ) -> None:
        self.on_get_binary(req, resp, media_id, "thumbnail", size)

    def on_get_tile(
        self,
        req: falcon.Request,
        resp: falcon.Response,
        media_id: str,
        **coordinates: str,
    ) -> None:
        _private_response(resp)
        number = self._authorized_fragment(req)
        identifier = _media_id(media_id)
        tiles = self._runtime.tiles
        if not tiles:
            raise falcon.HTTPNotFound()
        divisor = _tile_coordinate(coordinates["divisor"])
        x = _tile_coordinate(coordinates["x"])
        y = _tile_coordinate(coordinates["y"])
        media = self._runtime.service.get_fragment_media(number, identifier)
        if media is None or not can_read(cast(User, req.context["user"]), media):
            raise MediaNotFoundError(identifier)
        _check_revision(req, media)
        content = tiles.tile(media, divisor, x, y)
        if not content:
            raise falcon.HTTPNotFound()
        resp.content_type = "image/png"
        resp.data = content
