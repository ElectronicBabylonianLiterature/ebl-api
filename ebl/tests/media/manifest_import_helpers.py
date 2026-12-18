import io
from pathlib import Path
from typing import Iterable, Optional

from PIL import Image

from ebl.media.infrastructure.manifest_import import ManifestChecks, ManifestImport
from ebl.tests.media.in_memory_media import (
    InMemoryMediaRepository,
    InMemoryRepresentationStore,
)

SYSTEM = "arnaud-emar-vi-copies"


def write_image(
    path: Path, size: tuple[int, int] = (400, 300), fmt: str = "JPEG"
) -> None:
    buffer = io.BytesIO()
    Image.new("L", size, 255).save(buffer, format=fmt)
    path.write_bytes(buffer.getvalue())


def item(
    file_id: str = "p23/Msk.7222",
    fragments: Iterable[str] = ("Msk.7222",),
    **kwargs: object,
) -> dict[str, object]:
    return {
        "file": kwargs.pop("file", "Msk.7222_p23.jpg"),
        "fileId": file_id,
        "type": "COPY",
        "fragments": list(fragments),
        "caption": "Copy: Emar 6/1, p. 23",
        "attribution": "D. Arnaud",
        "references": [{"id": "arnaud1985textes"}],
        "authorizedScopes": ["read:ARNAUD-media"],
        **kwargs,
    }


def importer(
    images: Path,
    repository: Optional[InMemoryMediaRepository] = None,
    missing: Iterable[str] = (),
    missing_refs: Iterable[str] = (),
    pending: Iterable[str] = (),
) -> tuple[ManifestImport, InMemoryMediaRepository, InMemoryRepresentationStore]:
    repository = repository or InMemoryMediaRepository()
    store = InMemoryRepresentationStore()
    missing_fragments = set(missing)
    missing_references = set(missing_refs)
    pending_ids = set(pending)
    return (
        ManifestImport(
            repository,
            store,
            images,
            ManifestChecks(
                lambda numbers: {
                    number for number in numbers if str(number) in missing_fragments
                },
                lambda ids: set(ids) & missing_references,
                lambda media_id, _: str(media_id) in pending_ids,
            ),
        ),
        repository,
        store,
    )
