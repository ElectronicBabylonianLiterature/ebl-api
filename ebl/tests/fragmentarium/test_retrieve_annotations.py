from io import BytesIO

import pytest
from mockito import mock, verify
from PIL import Image

from ebl.fragmentarium import retrieve_annotations, retrieve_annotations_helpers
from ebl.fragmentarium.application.annotation_target import (
    AnnotationForbidden,
    AnnotationTarget,
)
from ebl.fragmentarium.domain.annotation import BoundingBox
from ebl.fragmentarium.retrieve_annotations_helpers import create_annotations
from ebl.tests.factories.annotation import (
    GeometryFactory,
)
from ebl.tests.fragmentarium.annotation_support import Editor, box, seed
from ebl.tests.media.factories import DEFAULT_MEDIA_ID, SECOND_PHOTO_MEDIA_ID
from ebl.transliteration.domain.museum_number import MuseumNumber


@pytest.fixture
def database(transactional_database):
    return transactional_database


def test_create_annotations(context, database, tmp_path):
    editor = Editor(database, context)
    editor.post([box()])
    versions = create_annotations(
        [editor.target], str(tmp_path), str(tmp_path), editor.context
    )
    assert versions == {editor.target: 1}
    manifest = tmp_path / "manifest.txt"
    retrieve_annotations_helpers.write_fragment_numbers(
        [editor.target], manifest, versions
    )
    assert manifest.read_text().endswith(f"{editor.target.revision}\t1\n")
    with pytest.raises(ValueError, match="empty directories"):
        create_annotations([], str(tmp_path), str(tmp_path), editor.context)
    assert next(tmp_path.glob("gt_K.1-*.txt")).read_text() == "10,24,10,24,KU\n"
    with Image.open(next(tmp_path.glob("*.png"))) as image:
        assert image.size == (100, 120)
    database["fragments"].update_one(
        {}, {"$set": {"authorizedScopes": ["read:CAIC-fragments"]}}
    )
    with pytest.raises(AnnotationForbidden):
        create_annotations(
            [editor.target],
            str(tmp_path / "fresh"),
            str(tmp_path / "fresh"),
            editor.context,
        )


def test_from_relative_to_absolute_coordinates():
    geometry = GeometryFactory.build(x=0, y=0, width=100, height=100)
    shape = (640, 480)
    assert BoundingBox.from_relative_coordinates(
        geometry.x,
        geometry.y,
        geometry.width,
        geometry.height,
        image_width=shape[0],
        image_height=shape[1],
    ) == (BoundingBox(0, 0, 640, 480))


def test_write_annotations(tmp_path):
    dir = tmp_path / "annotations"
    dir.mkdir()
    file_name = dir / "annotation_1.txt"
    bounding_boxes = [BoundingBox(0.1, 1, 2, 100.543), BoundingBox(10, 11, 12, 13)]
    retrieve_annotations_helpers.write_annotations(
        file_name, bounding_boxes, ["KUR", "A.GUD×KUR"]
    )
    assert file_name.read_text() == "0,1,2,100,KUR\n10,11,12,13,A.GUD×KUR\n"


def test_write_fragment_numbers(tmp_path):
    annotations = [
        AnnotationTarget.parse(MuseumNumber.of(f"K.{i}"), DEFAULT_MEDIA_ID, "rev")
        for i in range(1, 6)
    ]
    dir = tmp_path / "annotations"
    dir.mkdir()
    file_name = dir / "Annotation_numbers.txt"
    retrieve_annotations_helpers.write_fragment_numbers(annotations, file_name)
    result = "\n".join(
        [
            f"{annotation.number}\t{annotation.media_id}\t{annotation.revision}"
            for annotation in annotations
        ]
    )
    assert file_name.read_text() == f"Total of 5 Annotations\n{result}\n"


def test_argument_parsing_only_one_argument():
    import argparse

    try:
        retrieve_annotations.main(["--output_annotations", "/some/path"])
        raise AssertionError("Should have raised ArgumentError")
    except argparse.ArgumentError as e:
        assert "Either specify both argument options or none at all" in str(e)


def test_argument_parsing_defaults(when):
    mock_context = mock({"annotations_repository": mock(), "media": mock()})
    when(mock_context.annotations_repository).export_targets(None).thenReturn([])
    when(retrieve_annotations).create_context().thenReturn(mock_context)

    created_dirs = []

    def track_create_directory(path):
        created_dirs.append(path)

    when(retrieve_annotations).create_directory(...).thenAnswer(
        lambda path: track_create_directory(path)
    )
    when(retrieve_annotations).create_annotations(...).thenReturn(None)
    when(retrieve_annotations).write_fragment_numbers(...).thenReturn(None)

    retrieve_annotations.main([])

    assert "annotations" in created_dirs
    assert "annotations/annotations" in created_dirs
    assert "annotations/imgs" in created_dirs
    verify(retrieve_annotations, times=3).create_directory(...)


def test_cmyk_export_preserves_upright_dimensions_and_crops(
    context, database, tmp_path
):
    editor = Editor(database, context)
    with Image.new("CMYK", (100, 120), (0, 255, 255, 0)) as source, BytesIO() as data:
        exif = Image.Exif()
        exif[274] = 6
        source.save(data, format="JPEG", exif=exif)
        target = seed(
            editor.repository,
            editor.runtime,
            editor.number,
            SECOND_PHOTO_MEDIA_ID,
            source=data.getvalue(),
        )
    assert editor.post([box()], target=target).status_code == 200
    create_annotations([target], str(tmp_path), str(tmp_path), editor.context)
    with Image.open(next(tmp_path.glob("*.png"))) as exported:
        assert exported.mode == "RGB"
        assert exported.size == (120, 100)
        assert exported.getpixel((0, 0)) == (255, 0, 0)
    assert next(tmp_path.glob("gt_*.txt")).read_text() == "12,20,12,20,KU\n"
