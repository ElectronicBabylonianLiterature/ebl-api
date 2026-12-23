from dataclasses import dataclass
from typing import Sequence

from ebl.errors import DataError
from ebl.fragmentarium.domain.annotation import AnnotationData


@dataclass(frozen=True)
class ReadingLabel:
    sign_name: str
    value: str
    sub_index: int | None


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


def expected_reading(
    line: dict, path: Sequence[int], data: AnnotationData, readings: set[ReadingLabel]
) -> tuple[str, str]:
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
    expected = _terminal(token)
    if expected[0] == "HasSign" and not data.sign_name.strip():
        raise DataError("A sign name is required for a linked sign.")
    if token.get("sign"):
        if token["sign"]["cleanValue"] != data.sign_name:
            raise DataError("Sign name differs from the explicit sign.")
    elif data.sign_name and expected[0] in (
        "HasSign",
        "PartiallyBroken",
        "Number",
        "Damaged",
    ):
        readings.add(
            ReadingLabel(data.sign_name, token["name"].lower(), token.get("subIndex"))
        )
    elif data.sign_name and expected[0] == "CompoundGrapheme":
        readings.add(ReadingLabel(data.sign_name, token["cleanValue"].lower(), 1))
    return expected
