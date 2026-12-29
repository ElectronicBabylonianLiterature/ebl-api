from dataclasses import dataclass

from ebl.common.domain.scopes import Scope
from ebl.errors import ConflictError, DataError
from ebl.media.application.media_access import can_read
from ebl.media.application.media_errors import MediaNotFoundError
from ebl.media.application.media_runtime import MediaRuntime, annotation_size_issue
from ebl.media.application.media_stored import StoredMedia
from ebl.media.application.media_tiles import revision_for
from ebl.media.domain import MediaId, MediaType
from ebl.transliteration.domain.museum_number import MuseumNumber
from ebl.users.domain.user import User

STALE = "Annotations changed. Reload this photograph before saving again."
HISTORICAL = (
    "Historical annotations need review. Ask a curator to verify their original "
    "photograph and coordinate frame before editing."
)


class AnnotationForbidden(Exception):
    pass


@dataclass(frozen=True)
class ExportSelection:
    numbers: tuple[str, ...]
    exclude: bool = False


@dataclass(frozen=True)
class AnnotationTarget:
    number: MuseumNumber
    media_id: MediaId
    revision: str

    @classmethod
    def parse(
        cls, number: MuseumNumber, identifier: str, revision: str
    ) -> "AnnotationTarget":
        try:
            if not isinstance(revision, str) or not revision:
                raise ValueError()
            return cls(number, MediaId(identifier), revision)
        except (TypeError, ValueError) as error:
            raise DataError("Specify one photo ID and original revision.") from error

    @property
    def key(self) -> dict:
        return {"fragmentNumber": str(self.number), "mediaId": str(self.media_id)}

    @property
    def crop_key(self) -> dict:
        return {
            "fragment_number": str(self.number),
            "mediaId": str(self.media_id),
            "revision": self.revision,
        }

    def authorize(
        self, runtime: MediaRuntime, user: User, fragment: dict
    ) -> StoredMedia:
        scopes = [
            Scope.from_string(item) for item in fragment.get("authorizedScopes", [])
        ]
        if not user.can_read_fragment(scopes):
            raise AnnotationForbidden()
        stored = runtime.service.get_stored_fragment_media(self.number, self.media_id)
        if (
            stored is None
            or stored.media.type is not MediaType.PHOTO
            or not can_read(user, stored.media)
        ):
            raise MediaNotFoundError(self.media_id)
        if (
            stored.media.representations.original.checksum is None
            or revision_for(stored.media) != self.revision
        ):
            raise ConflictError("Photo changed. Reload and verify the original.")
        return stored


def require_ready(runtime: MediaRuntime, stored: StoredMedia) -> None:
    media = stored.media
    if issue := annotation_size_issue(media.representations.original):
        raise ConflictError(issue)
    tiles = (
        runtime.tiles.available([media]).get(str(media.id)) if runtime.tiles else None
    )
    if not runtime.annotation_ready(stored, tiles):
        raise ConflictError(
            "Verify the owned original and bounded display. Rebuild verified tiles "
            "for photographs over 40 megapixels."
        )
