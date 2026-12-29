import pytest

from ebl.fragmentarium.domain.annotation import AnnotationValueType, BoundingBox
from ebl.fragmentarium.retrieve_annotations_helpers import (
    MANUAL_SIGN_NAME_FIXES,
    MINIMUM_BOUNDING_BOX_SIZE,
    create_directory,
    filter_empty_annotation,
    parse_annotations,
    prepare_annotations,
    sign_to_sign_ground_truth,
    write_annotations,
)
from ebl.tests.factories.annotation import (
    AnnotationDataFactory,
    AnnotationFactory,
    AnnotationsFactory,
    GeometryFactory,
)


def test_filter_empty_annotation_rejects_a_box_below_the_minimum() -> None:
    annotation = AnnotationFactory.build(
        geometry=GeometryFactory.build(width=MINIMUM_BOUNDING_BOX_SIZE / 2, height=10.0)
    )

    assert filter_empty_annotation(annotation) is False


def test_filter_empty_annotation_keeps_a_box_at_or_above_the_minimum() -> None:
    annotation = AnnotationFactory.build(
        geometry=GeometryFactory.build(width=10.0, height=10.0)
    )

    assert filter_empty_annotation(annotation) is True


@pytest.mark.parametrize(
    "annotation_type",
    [
        AnnotationValueType.SURFACE_AT_LINE,
        AnnotationValueType.RULING_DOLLAR_LINE,
        AnnotationValueType.BLANK,
        AnnotationValueType.ColumnAtLine,
        AnnotationValueType.STRUCT,
        AnnotationValueType.UnclearSign,
    ],
)
def test_sign_to_sign_ground_truth_returns_the_type_name(annotation_type) -> None:
    data = AnnotationDataFactory.build(type=annotation_type)

    assert sign_to_sign_ground_truth(data) == annotation_type.name


def test_unconfirmed_prediction_cannot_supply_a_training_label() -> None:
    data = AnnotationDataFactory.build(
        type=AnnotationValueType.PREDICTED, sign_name="NUN", value=""
    )
    assert sign_to_sign_ground_truth(data) == AnnotationValueType.UnclearSign.name


def test_sign_to_sign_ground_truth_marks_a_partially_broken_sign() -> None:
    data = AnnotationDataFactory.build(
        type=AnnotationValueType.PARTIALLY_BROKEN, sign_name="NUN", value="nun"
    )

    assert sign_to_sign_ground_truth(data) == "NUN?"


def test_sign_to_sign_ground_truth_falls_through_to_the_parsed_sign() -> None:
    data = AnnotationDataFactory.build(
        type=AnnotationValueType.HAS_SIGN, sign_name="NUN", value="nun"
    )

    assert sign_to_sign_ground_truth(data) == "NUN"


@pytest.mark.parametrize("degenerate", ["", "?", "nun"])
def test_sign_to_sign_ground_truth_rejects_a_degenerate_label(
    monkeypatch, degenerate: str
) -> None:
    monkeypatch.setitem(MANUAL_SIGN_NAME_FIXES, "broken", degenerate)
    data = AnnotationDataFactory.build(
        type=AnnotationValueType.HAS_SIGN, sign_name="broken", value="broken"
    )

    with pytest.raises(ValueError, match="empty ground truth label"):
        sign_to_sign_ground_truth(data)


def test_sign_to_sign_ground_truth_names_the_offending_annotation(
    monkeypatch,
) -> None:
    monkeypatch.setitem(MANUAL_SIGN_NAME_FIXES, "broken", "")
    data = AnnotationDataFactory.build(
        type=AnnotationValueType.HAS_SIGN, sign_name="broken", value="broken"
    )

    with pytest.raises(ValueError) as error:
        sign_to_sign_ground_truth(data)

    assert data.id in str(error.value)
    assert "broken" in str(error.value)


def test_parse_annotations_maps_a_lowercase_sign_name() -> None:
    data = AnnotationDataFactory.build(sign_name="ni", value="ni")

    assert parse_annotations(data) == "NI"


def test_parse_annotations_returns_a_digit_value_when_there_is_no_sign_name() -> None:
    data = AnnotationDataFactory.build(sign_name="", value="12")

    assert parse_annotations(data) == "12"


def test_parse_annotations_maps_a_non_digit_value_when_there_is_no_sign_name() -> None:
    data = AnnotationDataFactory.build(sign_name="", value="engur")

    assert parse_annotations(data) == "LAGAB×HAL"


def test_parse_annotations_falls_back_to_unclear_sign_on_an_unknown_value() -> None:
    data = AnnotationDataFactory.build(sign_name="", value="not-a-known-sign")

    assert parse_annotations(data) == AnnotationValueType.UnclearSign.name


def test_sign_to_sign_ground_truth_returns_the_matched_sign() -> None:
    data = AnnotationDataFactory.build(
        type=AnnotationValueType.HAS_SIGN, sign_name="NUN", value="nun"
    )

    assert sign_to_sign_ground_truth(data) == "NUN"


def test_prepare_annotations_filters_by_type() -> None:
    kept = AnnotationFactory.build(
        geometry=GeometryFactory.build(width=10.0, height=10.0),
        data=AnnotationDataFactory.build(
            type=AnnotationValueType.HAS_SIGN, sign_name="NUN", value="nun"
        ),
    )
    filtered = AnnotationFactory.build(
        geometry=GeometryFactory.build(width=10.0, height=10.0),
        data=AnnotationDataFactory.build(type=AnnotationValueType.BLANK),
    )
    annotations = AnnotationsFactory.build(annotations=(kept, filtered))

    bounding_boxes, signs = prepare_annotations(
        annotations, 100, 100, to_filter=[AnnotationValueType.BLANK]
    )

    assert signs == ["NUN"]
    assert len(bounding_boxes) == 1


def test_write_annotations_rejects_mismatched_lengths(tmp_path) -> None:
    annotations = AnnotationsFactory.build(
        annotations=(
            AnnotationFactory.build(
                geometry=GeometryFactory.build(width=10.0, height=10.0),
                data=AnnotationDataFactory.build(
                    type=AnnotationValueType.HAS_SIGN, sign_name="NUN", value="nun"
                ),
            ),
        )
    )
    bounding_boxes, _ = prepare_annotations(annotations, 100, 100)

    with pytest.raises(ValueError, match="Bounding boxes and signs must match."):
        write_annotations(tmp_path / "gt.txt", bounding_boxes, [])


def test_create_directory_creates_a_missing_directory(tmp_path) -> None:
    target = tmp_path / "annotations"

    create_directory(str(target))

    assert target.is_dir()


@pytest.mark.parametrize("label", ["KU,NU", "KU\nNU", "KU\rNU"])
def test_training_labels_cannot_add_fields_or_rows(tmp_path, label):
    with pytest.raises(ValueError, match="training label"):
        write_annotations(tmp_path / "out.txt", [BoundingBox(0, 0, 1, 1)], [label])


def test_create_directory_preserves_an_existing_directory(tmp_path) -> None:
    target = tmp_path / "annotations"
    target.mkdir()
    (target / "stale.txt").write_text("stale")

    create_directory(str(target))

    assert target.is_dir()
    assert (target / "stale.txt").read_text() == "stale"
