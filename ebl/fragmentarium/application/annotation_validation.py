from hashlib import sha256
from math import isfinite
from typing import Sequence

from marshmallow import ValidationError

from ebl.errors import ConflictError, DataError
from ebl.fragmentarium.application.annotation_pixels import MAX_BOXES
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
        # Crop references and classifications are exclusively server-managed.
        editable = [
            {"geometry": row["geometry"], "data": row["data"]} for row in entries
        ]
        for row in editable:
            if not isinstance(row["geometry"], dict) or any(
                type(value) not in (int, float) for value in row["geometry"].values()
            ):
                raise DataError("Coordinates must be numbers.")
        return AnnotationSchema(many=True).load(editable)
    except (ValidationError, TypeError, KeyError, OverflowError) as error:
        raise DataError("Invalid annotation geometry, ID or token path.") from error


def _terminal(token: dict) -> tuple[str, str]:
    kind = token["type"]
    if kind == "UnclearSign":
        return kind, "x"
    if kind == "CompoundGrapheme" and "BROKEN_AWAY" not in token["enclosureType"]:
        return kind, token["cleanValue"]
    if kind not in {"Reading", "Logogram", "Number"}:
        raise DataError("Annotation path must end on an annotatable sign.")
    if token.get("sign"):
        return "HasSign", token["cleanValue"]
    parts = token["nameParts"] + token.get("nameBreaks", [])
    broken = ["BROKEN_AWAY" in part["enclosureType"] for part in parts]
    if broken and all(broken):
        raise DataError("Completely broken signs cannot be annotated.")
    if "#" in token["flags"]:
        kind = "Damaged"
    elif any(broken):
        kind = "PartiallyBroken"
    elif kind != "Number":
        kind = "HasSign"
    return kind, token["cleanValue"]


def _expected(line: dict, path: Sequence[int]) -> tuple[str, str]:
    if list(path) == [0]:
        if line["type"] == "SurfaceAtLine":
            return line["type"], line["surface_label"]["surface"]
        if line["type"] == "ColumnAtLine":
            return line["type"], str(line["column_label"]["column"])
        if line["type"] == "RulingDollarLine":
            return line["type"], line["number"]
    if line["type"] != "TextLine" or not path:
        raise DataError(
            "Annotation path does not identify a sign or structural marker."
        )
    token = line["content"][path[0]]
    for index in path[1:]:
        token = token["parts"][index]
    return _terminal(token)


def _label(data: AnnotationData, lines: list, labels: list[str]) -> str:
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
        expected_type, value = _expected(lines[path[0]], path[1:])
    except (IndexError, TypeError, KeyError) as error:
        raise DataError("Annotation path does not resolve in this fragment.") from error
    if kind != expected_type:
        raise DataError("Annotation type does not match the selected token.")
    if data.value != value:
        raise ConflictError("Sign no longer matches the text. Reload the fragment.")
    return labels[path[0]] if data.type == AnnotationValueType.HAS_SIGN else ""


def _labels(text: Text) -> list[str]:
    # The editor indexes all lines except notes, including empty lines.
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
    return TextSchema().load(fragment.get("text", {"lines": []}))


def revision_of(text: Text) -> str:
    return sha256(text.atf.encode("utf-8")).hexdigest()


def validate_annotations(entries: Sequence[Annotation], text: Text) -> dict[str, str]:
    if len(entries) > MAX_BOXES:
        raise DataError("Too many annotations.")
    labels = _labels(text)
    lines = [
        line for line in TextSchema().dump(text)["lines"] if line["type"] != "NoteLine"
    ]
    result = {}
    for entry in entries:
        data, g = entry.data, entry.geometry
        if not data.id.strip() or data.id in result or len(data.id) > 256:
            raise DataError("Each annotation needs a unique nonempty ID.")
        if max(len(data.value), len(data.sign_name)) > 1024:
            raise DataError("Annotation label too long.")
        if (
            not all(isfinite(v) for v in (g.x, g.y, g.width, g.height))
            or min(g.x, g.y) < 0
            or min(g.width, g.height) <= 0
            or max(g.x + g.width, g.y + g.height) > 100 + 1e-9
        ):
            raise DataError(
                "Annotation must be a positive rectangle inside the photograph."
            )
        result[data.id] = _label(data, lines, labels)
    return result
