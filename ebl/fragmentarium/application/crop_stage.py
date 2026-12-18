from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from tempfile import SpooledTemporaryFile

from gridfs.errors import CorruptGridFile

from ebl.errors import ConflictError, DataError
from ebl.fragmentarium.application.annotation_images import AnnotationImages
from ebl.fragmentarium.application.annotation_pixels import (
    CropBatchLimit,
    CropOutputLimit,
)
from ebl.fragmentarium.application.cropped_sign_image import Base64, CroppedSignImage
from ebl.fragmentarium.domain.annotation import Annotation
from ebl.media.application.media_errors import StoredRepresentationMissingError
from ebl.media.application.media_stored import StoredMedia
from ebl.transliteration.domain.museum_number import MuseumNumber


@dataclass
class CropStage:
    stream: SpooledTemporaryFile[bytes]
    stored: StoredMedia
    number: MuseumNumber
    ids: dict[str, str] = field(default_factory=dict)

    def prepare(
        self, images: AnnotationImages, changed: Sequence[Annotation], rebuild: bool
    ) -> None:
        if not changed:
            return
        try:
            self._batch(images, changed, rebuild, splits=2)
        except (StoredRepresentationMissingError, CorruptGridFile) as error:
            raise ConflictError(
                "Photo data unavailable. Verify storage before saving."
            ) from error
        except ValueError as error:
            raise DataError(
                "Check crop sizes and photo integrity or save fewer changes."
            ) from error

    def _batch(
        self,
        images: AnnotationImages,
        entries: Sequence[Annotation],
        rebuild: bool,
        splits: int,
    ) -> None:
        try:
            crops = images.crops(self.stored, entries)
        except CropBatchLimit as error:
            # Interactive saves can split encoded output only. The original
            # attempt must pass all input, tile and aggregate pixel limits.
            if len(entries) < 2 or (
                not rebuild and (splits <= 0 or not isinstance(error, CropOutputLimit))
            ):
                raise
            midpoint = len(entries) // 2
            self._batch(images, entries[:midpoint], rebuild, splits - 1)
            self._batch(images, entries[midpoint:], rebuild, splits - 1)
            return
        if len(crops) != len(entries):
            raise DataError("Incomplete crops. Verify the source and retry.")
        for index, entry in enumerate(entries):
            content = crops[index]
            crop = CroppedSignImage.create(content, self.number)
            self.ids[entry.data.id] = crop.image_id
            self.stream.write(content.encode("ascii") + b"\n")

    def __iter__(self) -> Iterator[CroppedSignImage]:
        self.stream.seek(0)
        for identifier in self.ids.values():
            line = self.stream.readline()
            if not line.endswith(b"\n"):
                raise DataError("Incomplete staged crop.")
            yield CroppedSignImage(
                identifier, Base64(line[:-1].decode("ascii")), self.number
            )
