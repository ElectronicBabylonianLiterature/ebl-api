from typing import BinaryIO, Optional, Sequence

import attr

from ebl.media.domain import (
    Media,
    MediaChecksum,
    MediaId,
    MediaRepresentation,
    ThumbnailSize,
)
from ebl.media.domain.mime import is_supported_raster_mime_type
from ebl.media.domain.validation import (
    instance_of,
    optional_instance_of,
    positive_int,
    tuple_or_empty,
)
from ebl.media.application.media_storage_identity import (
    StoredRepresentationHandle,
    StoredRepresentationRole,
)


def _readable_content(
    _instance: object, attribute: attr.Attribute, value: object
) -> None:
    if not callable(getattr(value, "read", None)):
        raise ValueError(f"Attribute {attribute.name} must be a readable stream.")


def _require_original_representation(representation: MediaRepresentation) -> None:
    if representation.checksum is None:
        raise ValueError("Original write representation must contain a checksum.")


def _require_preview_representation(representation: MediaRepresentation) -> None:
    if not is_supported_raster_mime_type(representation.mime_type):
        raise ValueError("Display and thumbnail write representations must be raster.")


def _thumbnail_handles_of(
    value: Optional[Sequence["StoredThumbnailRepresentation"]],
) -> tuple["StoredThumbnailRepresentation", ...]:
    return tuple_or_empty(value)


def _validate_thumbnail_handles(
    _instance: object,
    _attribute: attr.Attribute,
    value: Sequence["StoredThumbnailRepresentation"],
) -> None:
    sizes = [thumbnail.size for thumbnail in value]
    if len(sizes) != len(set(sizes)):
        raise ValueError("Stored media cannot contain duplicate thumbnail sizes.")


def _validate_unique_handles(value: Sequence["StoredRepresentationHandle"]) -> None:
    if len(value) != len(set(value)):
        raise ValueError(
            "Stored media cannot contain duplicate representation handles."
        )


def _superseded_handles(
    previous: "StoredMediaRepresentations", replacement: "StoredMediaRepresentations"
) -> tuple["StoredRepresentationHandle", ...]:
    """Handles of `previous` that `replacement` no longer references.

    Private because a representation state carries no media identity and so
    cannot tell whether both states describe the same media. Pairing two
    different media here would report every handle of one as deletable, which
    is why `StoredMedia.superseded_by` is the only exported way to reach it.
    """
    current = set(replacement.handles)
    return tuple(handle for handle in previous.handles if handle not in current)


@attr.s(auto_attribs=True, frozen=True)
class StoredThumbnailRepresentation:
    size: ThumbnailSize = attr.ib(validator=attr.validators.instance_of(ThumbnailSize))
    handle: StoredRepresentationHandle = attr.ib(
        validator=attr.validators.instance_of(StoredRepresentationHandle)
    )


@attr.s(auto_attribs=True, frozen=True)
class StoredMediaRepresentations:
    original: StoredRepresentationHandle = attr.ib(
        validator=attr.validators.instance_of(StoredRepresentationHandle)
    )
    thumbnails: tuple[StoredThumbnailRepresentation, ...] = attr.ib(
        factory=tuple,
        converter=_thumbnail_handles_of,
        validator=[
            attr.validators.deep_iterable(
                member_validator=attr.validators.instance_of(
                    StoredThumbnailRepresentation
                )
            ),
            _validate_thumbnail_handles,
        ],
    )
    display: Optional[StoredRepresentationHandle] = attr.ib(
        default=None,
        kw_only=True,
        validator=attr.validators.optional(
            attr.validators.instance_of(StoredRepresentationHandle)
        ),
    )

    @property
    def handles(self) -> Sequence[StoredRepresentationHandle]:
        handles = [self.original]
        if self.display is not None:
            handles.append(self.display)
        handles.extend(thumbnail.handle for thumbnail in self.thumbnails)
        return tuple(handles)

    def __attrs_post_init__(self) -> None:
        _validate_unique_handles(self.handles)

    def thumbnail(self, size: ThumbnailSize) -> Optional[StoredRepresentationHandle]:
        return next(
            (
                thumbnail.handle
                for thumbnail in self.thumbnails
                if thumbnail.size is size
            ),
            None,
        )


@attr.s(auto_attribs=True, frozen=True)
class StoredMedia:
    media: Media = attr.ib(validator=attr.validators.instance_of(Media))
    representations: StoredMediaRepresentations = attr.ib(
        validator=attr.validators.instance_of(StoredMediaRepresentations)
    )
    deletion_token: Optional[str] = attr.ib(
        default=None,
        kw_only=True,
        validator=attr.validators.optional(attr.validators.instance_of(str)),
    )

    def __attrs_post_init__(self) -> None:
        media_thumbnails = dict(self.media.representations.thumbnails)
        if any(
            handle.media_id != self.media.id for handle in self.representations.handles
        ):
            raise ValueError("Stored representation handles must belong to the media.")
        if (
            self.representations.original.role is not StoredRepresentationRole.ORIGINAL
            or self.representations.original.representation
            != self.media.representations.original
        ):
            raise ValueError("Stored original role and metadata must match.")
        if self.representations.display is not None and (
            self.representations.display.role is not StoredRepresentationRole.DISPLAY
            or self.representations.display.representation
            != self.media.representations.display
        ):
            raise ValueError("Stored display role and metadata must match.")
        if any(
            thumbnail.handle.role is not StoredRepresentationRole.THUMBNAIL
            or thumbnail.handle.thumbnail_size is not thumbnail.size
            or thumbnail.handle.representation != media_thumbnails.get(thumbnail.size)
            for thumbnail in self.representations.thumbnails
        ):
            raise ValueError("Stored thumbnail role and metadata must match.")
        display_mismatch = (
            self.media.representations.display is None
            and self.representations.display is not None
        ) or (
            self.media.representations.display is not None
            and self.representations.display is None
        )
        media_thumbnail_sizes = {
            size for size, _ in self.media.representations.thumbnails
        }
        stored_thumbnail_sizes = {
            thumbnail.size for thumbnail in self.representations.thumbnails
        }
        if display_mismatch or media_thumbnail_sizes != stored_thumbnail_sizes:
            raise ValueError("Stored media representations must match media metadata.")

    def superseded_by(
        self, replacement: "StoredMedia"
    ) -> Sequence[StoredRepresentationHandle]:
        """Handles this media no longer references after `replacement` becomes current.

        The only supported way to compute cleanup candidates, and the only
        handles a caller may delete after a successful replacement. Handles
        still current in `replacement` are never returned, so a metadata-only
        replacement supersedes nothing.

        Rejects a replacement for a different media, which would otherwise report
        every handle of this one as safe to delete.
        """
        if self.media.id != replacement.media.id:
            raise ValueError("Cannot supersede stored state of a different media.")
        return _superseded_handles(self.representations, replacement.representations)


@attr.s(auto_attribs=True, frozen=True)
class OpenRepresentation:
    """One opened logical stored version.

    `representation.mime_type` is the only MIME authority for responses; the
    storage provider's own content type is never trusted. The caller owns
    `content` and must close it.
    """

    media_id: MediaId = attr.ib(validator=instance_of(MediaId))
    representation: MediaRepresentation = attr.ib(
        validator=instance_of(MediaRepresentation)
    )
    content: BinaryIO = attr.ib(validator=_readable_content)
    length: int = attr.ib(validator=positive_int)

    def __attrs_post_init__(self) -> None:
        if self.length != self.representation.file_size:
            raise ValueError(
                "Opened content length must match representation metadata."
            )


@attr.s(auto_attribs=True, frozen=True)
class _RepresentationWriteRequest:
    media_id: MediaId = attr.ib(validator=instance_of(MediaId))
    content: BinaryIO = attr.ib(validator=_readable_content)
    representation: MediaRepresentation = attr.ib(
        validator=instance_of(MediaRepresentation)
    )


@attr.s(auto_attribs=True, frozen=True)
class OriginalRepresentationWriteRequest(_RepresentationWriteRequest):
    def __attrs_post_init__(self) -> None:
        _require_original_representation(self.representation)


@attr.s(auto_attribs=True, frozen=True)
class DisplayRepresentationWriteRequest(_RepresentationWriteRequest):
    # Only the trusted generator that decoded this exact source sets this field.
    source_checksum: Optional[MediaChecksum] = attr.ib(
        default=None, kw_only=True, validator=optional_instance_of(MediaChecksum)
    )

    def __attrs_post_init__(self) -> None:
        _require_preview_representation(self.representation)


@attr.s(auto_attribs=True, frozen=True)
class ThumbnailRepresentationWriteRequest(_RepresentationWriteRequest):
    thumbnail_size: ThumbnailSize = attr.ib(validator=instance_of(ThumbnailSize))

    def __attrs_post_init__(self) -> None:
        _require_preview_representation(self.representation)
