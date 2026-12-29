from hashlib import sha256
from math import isfinite
from typing import Callable, Sequence, cast

from marshmallow import ValidationError

from ebl.errors import ConflictError, DataError
from ebl.fragmentarium.application.annotation_pixels import MAX_BOXES
from ebl.fragmentarium.application.annotation_readings import (
    ReadingLabel,
    expected_reading,
)
from ebl.fragmentarium.application.annotations_schema import AnnotationSchema
from ebl.fragmentarium.domain.annotation import (
    Annotation,
    AnnotationData,
    AnnotationValueType,
)
from ebl.transliteration.application.text_schema import TextSchema
from ebl.transliteration.domain.at_line import (
    ColumnAtLine,
    ObjectAtLine,
    SealAtLine,
    SurfaceAtLine,
)
from ebl.transliteration.domain.line_label import LineLabel
from ebl.transliteration.domain.note_line import NoteLine
from ebl.transliteration.domain.text import Text
from ebl.transliteration.domain.text_line import TextLine

STANDALONE = {"Blank": "", "Predicted": "", "Struct": "struct"}


def parse_annotations(entries: list) -> Sequence[Annotation]:
    if not isinstance(entries, list) or len(entries) > MAX_BOXES:
        raise DataError(f"Supply a list of at most {MAX_BOXES} annotations.")
    try:
        editable = [
            {"geometry": row["geometry"], "data": row["data"]} for row in entries
        ]
        for row in editable:
            if not isinstance(row["geometry"], dict) or any(
                type(value) not in (int, float) for value in row["geometry"].values()
            ):
                raise DataError("Coordinates must be numbers.")
        return cast(Sequence[Annotation], AnnotationSchema(many=True).load(editable))
    except (ValidationError, TypeError, KeyError, OverflowError) as error:
        raise DataError("Invalid annotation geometry, ID or token path.") from error


def _label(
    data: AnnotationData, lines: list, labels: list[str], readings: set[ReadingLabel]
) -> str:
    path, kind = data.path, data.type.value
    if not path and kind == "UnclearSign" and data.value == "x":
        return ""
    if kind in STANDALONE:
        if path or data.value != STANDALONE[kind]:
            raise DataError("Invalid standalone annotation.")
        return ""
    if not path or len(path) > 16 or any(type(i) is not int or i < 0 for i in path):
        raise DataError("Invalid annotation token path.")
    try:
        expected_type, value = expected_reading(
            lines[path[0]], path[1:], data, readings
        )
    except (IndexError, TypeError, KeyError) as error:
        raise DataError("Annotation path does not resolve in this fragment.") from error
    if kind != expected_type:
        raise DataError("Annotation type does not match the selected token.")
    if data.value != value:
        raise ConflictError("Sign no longer matches the text. Reload the fragment.")
    return labels[path[0]] if data.type == AnnotationValueType.HAS_SIGN else ""


def _labels(text: Text) -> list[str]:
    current = LineLabel(None, None, None, None, None)
    labels = []
    for line in text.lines:
        if isinstance(line, NoteLine):
            continue
        if isinstance(line, ColumnAtLine):
            current = current.set_column(line.column_label)
        elif isinstance(line, SurfaceAtLine):
            current = current.set_surface(line.surface_label)
        elif isinstance(line, ObjectAtLine):
            current = current.set_object(line.label)
        elif isinstance(line, SealAtLine):
            current = current.set_seal(line.number)
        label = (
            current.set_line_number(line.line_number)
            if isinstance(line, TextLine)
            else current
        )
        labels.append(label.formatted_label)
    return labels


def text_of(fragment: dict) -> Text:
    return cast(Text, TextSchema().load(fragment.get("text", {"lines": []})))


def revision_of(text: Text) -> str:
    return sha256(text.atf.encode("utf-8")).hexdigest()


def _validate_entry(entry: Annotation, result: dict[str, str]) -> None:
    data, g = entry.data, entry.geometry
    if not data.id.strip() or data.id in result or len(data.id) > 256:
        raise DataError("Each annotation needs a unique nonempty ID.")
    if max(len(data.value), len(data.sign_name)) > 1024:
        raise DataError("Annotation label too long.")
    if any(character in data.sign_name for character in ",\r\n\x00"):
        raise DataError("Invalid annotation sign name.")
    if (
        not all(isfinite(v) for v in (g.x, g.y, g.width, g.height))
        or min(g.x, g.y) < 0
        or min(g.width, g.height) <= 0
        or max(g.x + g.width, g.y + g.height) > 100 + 1e-9
    ):
        raise DataError(
            "Annotation must be a positive rectangle inside the photograph."
        )


def validate_annotations(
    entries: Sequence[Annotation],
    text: Text,
    verify_readings: Callable[[set[ReadingLabel]], None] | None = None,
) -> dict[str, str]:
    if len(entries) > MAX_BOXES:
        raise DataError("Too many annotations.")
    labels = _labels(text)
    document = cast(dict, TextSchema().dump(text))
    lines = [line for line in document["lines"] if line["type"] != "NoteLine"]
    result = {}
    linked_paths: set[tuple[int, ...]] = set()
    readings: set[ReadingLabel] = set()
    for entry in entries:
        _validate_entry(entry, result)
        data = entry.data
        result[data.id] = _label(data, lines, labels, readings)
        if data.path:
            path = tuple(data.path)
            if path in linked_paths:
                raise DataError("A reading can only be linked once per photograph.")
            linked_paths.add(path)
    if readings and verify_readings:
        verify_readings(readings)
    return result
