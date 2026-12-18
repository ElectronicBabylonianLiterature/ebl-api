import os
from contextlib import closing
from itertools import zip_longest
from os.path import join
from pathlib import Path
from typing import Sequence, Tuple, Union
from urllib.parse import quote

from PIL import Image, ImageOps

from ebl.context import Context
from ebl.fragmentarium.application.annotation_target import AnnotationTarget
from ebl.fragmentarium.application.annotation_validation import (
    parse_annotations as parse_boxes,
)
from ebl.fragmentarium.application.annotation_validation import (
    validate_annotations,
)
from ebl.fragmentarium.application.annotations_service import read_snapshot
from ebl.fragmentarium.domain.annotation import (
    Annotation,
    AnnotationData,
    Annotations,
    AnnotationValueType,
    BoundingBox,
)
from ebl.media.application.photo_color import display_pixels
from ebl.media.application.media_runtime import MAX_SOURCE_BYTES
from ebl.media.domain.representations import MAX_RASTER_PIXELS
from ebl.media.infrastructure.media_binary_validation import verified_content
from ebl.users.domain.user import Guest

MINIMUM_BOUNDING_BOX_SIZE = 0.3


def filter_empty_annotation(annotation: Annotation) -> bool:
    sizes = annotation.geometry.width, annotation.geometry.height
    if any(size < MINIMUM_BOUNDING_BOX_SIZE for size in sizes):
        print(
            f"AnnotationData with id: '{annotation.data.id}' has bounding box smaller "
            f"than minimum size"
        )
        return False
    else:
        return True


def filter_annotation(
    annotation: Annotation, to_filter: Sequence[AnnotationValueType]
) -> bool:
    return annotation.data.type not in to_filter and filter_empty_annotation(annotation)


TYPES_MATCHED_BY_NAME = (
    AnnotationValueType.SURFACE_AT_LINE,
    AnnotationValueType.RULING_DOLLAR_LINE,
    AnnotationValueType.BLANK,
    AnnotationValueType.ColumnAtLine,
    AnnotationValueType.STRUCT,
    AnnotationValueType.UnclearSign,
)


MANUAL_SIGN_NAME_FIXES = {
    "ni": "NI",
    "pa": "PA",
    "šam": "U₂",
    "ti": "TI",
    "li": "LI",
    "NUN": "NUN",
    "ŠU": "ŠU",
    "GUR": "GUR",
    "engur": "LAGAB×HAL",
    "BE": "BAD",
    "NA": "NA",
}


def _match_ground_truth(annotation_data: AnnotationData) -> str:
    annotation_type = annotation_data.type
    if annotation_type == AnnotationValueType.PREDICTED:
        return AnnotationValueType.UnclearSign.name
    if annotation_type in TYPES_MATCHED_BY_NAME:
        return annotation_type.name
    suffix = "?" if annotation_type == AnnotationValueType.PARTIALLY_BROKEN else ""
    return f"{parse_annotations(annotation_data)}{suffix}"


def _is_degenerate_label(ground_truth: str) -> bool:
    return ground_truth in ("", "?") or ground_truth.islower()


def sign_to_sign_ground_truth(annotation_data: AnnotationData) -> str:
    ground_truth = _match_ground_truth(annotation_data)
    if _is_degenerate_label(ground_truth):
        raise ValueError(
            f"AnnotationData with id: '{annotation_data.id}', "
            f"value: '{annotation_data.value}', "
            f"sign: '{annotation_data.sign_name}' and "
            f"type: '{annotation_data.type.value}' "
            f"results in an empty ground truth label"
        )
    return ground_truth


def parse_annotations(annotation_data: AnnotationData) -> str:
    try:
        if annotation_data.sign_name != "":
            return (
                MANUAL_SIGN_NAME_FIXES[annotation_data.sign_name]
                if annotation_data.sign_name.islower()
                else annotation_data.sign_name
            )
        if annotation_data.value.isdigit():
            return annotation_data.value
        else:
            return MANUAL_SIGN_NAME_FIXES[annotation_data.value]
    except (KeyError, AttributeError) as e:
        print(e)
        print(annotation_data)
        return AnnotationValueType.UnclearSign.name


def prepare_annotations(
    annotation: Annotations,
    image_width: int,
    image_height: int,
    to_filter: Sequence[AnnotationValueType] = (),
) -> Tuple[Sequence[BoundingBox], Sequence[str]]:
    annotations_with_signs = list(
        filter(lambda x: filter_annotation(x, to_filter), annotation.annotations)
    )

    bounding_boxes = BoundingBox.from_annotations(
        image_width, image_height, annotations_with_signs
    )
    signs = [
        sign_to_sign_ground_truth(annotation.data)
        for annotation in annotations_with_signs
    ]

    return bounding_boxes, signs


def create_annotations(
    annotation_collection: Sequence[AnnotationTarget],
    output_folder_annotations: str,
    output_folder_images: str,
    context: Context,
    to_filter: Sequence[AnnotationValueType] = (),
) -> dict[AnnotationTarget, int]:
    """The offline exporter has no authenticated user. Only export public data."""
    runtime = context.media
    if runtime is None:
        raise RuntimeError("Enable the media API for annotation export.")
    for folder in (output_folder_annotations, output_folder_images):
        create_directory(folder)
        if any(Path(folder).iterdir()):
            raise ValueError("Choose empty directories for this export.")
    versions = {}
    for target in annotation_collection:
        snapshot = read_snapshot(
            context.annotations_repository, runtime, target, Guest()
        )
        if not snapshot.previous or not snapshot.previous["annotations"]:
            raise ValueError("Annotation set no longer available.")
        entries = parse_boxes(snapshot.previous["annotations"])
        validate_annotations(
            entries, snapshot.text, context.annotations_repository.verify_readings
        )
        handle = snapshot.stored.representations.original
        rep = handle.representation
        if rep.width * rep.height > MAX_RASTER_PIXELS or not runtime.store.is_owned(
            handle
        ):
            raise ValueError("Export requires an owned original up to 40 megapixels.")
        opened = runtime.store.open_representation(handle)
        with closing(opened.content) as stream:
            if opened.media_id != target.media_id or opened.representation != rep:
                raise ValueError("Photo changed during export.")
            with (
                verified_content(stream, rep, MAX_SOURCE_BYTES) as content,
                Image.open(content) as raw,
            ):
                with ImageOps.exif_transpose(raw) as image:
                    boxes, signs = prepare_annotations(
                        Annotations(target.number, entries), *image.size, to_filter
                    )
                    if snapshot != read_snapshot(
                        context.annotations_repository, runtime, target, Guest()
                    ):
                        raise ValueError("Annotation set changed during export.")
                    fragment = quote(str(target.number), safe="")
                    name = f"{fragment}-{target.media_id}-{target.revision}-{snapshot.version}"
                    with open(
                        join(output_folder_images, f"{name}.png"), "xb"
                    ) as output:
                        display_pixels(image).save(output, format="PNG")
                    write_annotations(
                        join(output_folder_annotations, f"gt_{name}.txt"), boxes, signs
                    )
                    versions[target] = snapshot.version
    return versions


def write_annotations(
    path: Union[str, Path], bounding_boxes: Sequence[BoundingBox], signs: Sequence[str]
) -> None:
    with open(path, "x", encoding="utf-8") as file:
        for bounding_box, sign in zip_longest(bounding_boxes, signs):
            if bounding_box is None or sign is None:
                raise ValueError("Bounding boxes and signs must match.")
            if any(character in sign for character in ",\r\n\x00"):
                raise ValueError("Invalid training label.")
            rectangle_attributes = [
                str(int(rectangle_attribute))
                for rectangle_attribute in bounding_box.to_list()
            ]
            file.write(",".join(rectangle_attributes) + f",{sign}" + "\n")


def create_directory(path: str) -> None:
    os.makedirs(path, exist_ok=True)


def write_fragment_numbers(
    annotation_collection: Sequence[AnnotationTarget],
    path: Union[str, Path],
    versions: dict[AnnotationTarget, int] | None = None,
) -> None:
    with open(path, "x", encoding="utf-8") as file:
        file.write(f"Total of {len(annotation_collection)} Annotations\n")
        for annotation in annotation_collection:
            version = f"\t{versions[annotation]}" if versions is not None else ""
            file.write(
                f"{annotation.number}\t{annotation.media_id}\t{annotation.revision}{version}\n"
            )
