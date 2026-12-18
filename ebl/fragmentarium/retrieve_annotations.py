import argparse
import json
from datetime import date
from pathlib import Path
from uuid import uuid4


from ebl.app import create_context
from ebl.fragmentarium.domain.annotation import (
    AnnotationValueType,
)
from ebl.fragmentarium.domain.annotation import BoundingBox
from ebl.fragmentarium.retrieve_annotations_helpers import (
    create_annotations,
    create_directory,
    filter_annotation,
    filter_empty_annotation,
    parse_annotations,
    prepare_annotations,
    sign_to_sign_ground_truth,
    write_annotations,
    write_fragment_numbers,
)

__all__ = [
    "AnnotationValueType",
    "BoundingBox",
    "create_annotations",
    "create_directory",
    "filter_annotation",
    "filter_empty_annotation",
    "main",
    "parse_annotations",
    "prepare_annotations",
    "sign_to_sign_ground_truth",
    "write_annotations",
    "write_fragment_numbers",
]


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "-oa",
        "--output_annotations",
        type=str,
        default=None,
        help="Output Annotations Directory",
    )
    parser.add_argument(
        "-oi", "--output_imgs", type=str, default=None, help="Output Images Directory"
    )
    parser.add_argument(
        "-f",
        "--filter",
        type=str,
        help="filter from ./annotations.json has to 'finished', 'unfinished' or 'selected'",
    )
    parser.add_argument(
        "-c",
        "--classification",
        action="store_true",
        help="Get Signs for detection or classification",
    )
    args = parser.parse_args(argv)
    print("args:", args, "argv:", argv)

    if bool(args.output_annotations) ^ bool(args.output_imgs):
        raise argparse.ArgumentError(
            None, message="Either specify both argument options or none at all"
        )

    if args.output_annotations is None and args.output_imgs is None:
        create_directory("annotations")
        create_directory("annotations/annotations")
        create_directory("annotations/imgs")
        args.output_annotations = "./annotations/annotations"
        args.output_imgs = "./annotations/imgs"

    context = create_context()
    if not context.media:
        raise RuntimeError("Enable the media API for annotation export.")
    annotation_collection = context.annotations_repository.export_targets()

    if args.filter:
        if args.filter not in ["finished", "unfinished", "selected"]:
            raise argparse.ArgumentError(
                None,
                message="Filter has to be either 'finished', 'unfinished' or 'selected'",
            )
        print(f"'{args.filter}' Fragments are filtered.")
        if args.filter == "selected" or args.filter == "finished":
            with open("ebl/fragmentarium/annotations.json") as f:
                filter_fragments = json.load(f)[args.filter]
            annotation_collection = list(
                filter(
                    lambda elem: str(elem.number) in filter_fragments,
                    annotation_collection,
                )
            )
        else:
            with open("ebl/fragmentarium/annotations.json") as f:
                filter_fragments = json.load(f)["finished"]
            annotation_collection = list(
                filter(
                    lambda elem: str(elem.number) not in filter_fragments,
                    annotation_collection,
                )
            )

    if args.classification:
        TO_FILTER = [
            AnnotationValueType.RULING_DOLLAR_LINE,
            AnnotationValueType.SURFACE_AT_LINE,
            AnnotationValueType.BLANK,
            AnnotationValueType.ColumnAtLine,
            AnnotationValueType.STRUCT,
        ]
    else:
        TO_FILTER = [
            AnnotationValueType.RULING_DOLLAR_LINE,
            AnnotationValueType.ColumnAtLine,
        ]
    print(f"Following Annotation Types are filtered: {TO_FILTER}")

    output_annotations = str(args.output_annotations)
    versions = create_annotations(
        annotation_collection,
        output_annotations,
        args.output_imgs,
        context,
        to_filter=TO_FILTER,
    )
    annotations_parent = Path(output_annotations).parent
    annotations_file = (
        annotations_parent / f"Annotations_{date.today()}_{uuid4().hex}.txt"
    )
    write_fragment_numbers(
        annotation_collection,
        str(annotations_file),
        versions,
    )
    print("Done")


if __name__ == "__main__":
    """
    # for detection finished fragments are filtered
    poetry run python -m ebl.fragmentarium.retrieve_annotations -f
    # for classification
    poetry run python -m ebl.fragmentarium.retrieve_annotations -c
    """
    main()
