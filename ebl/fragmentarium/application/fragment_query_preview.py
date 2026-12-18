from typing import Any, Callable, Dict, List, Mapping, Sequence, cast

from marshmallow import EXCLUDE

from ebl.fragmentarium.application.fragment_query_locations import locations_of_data
from ebl.transliteration.application.line_schemas import TextLineSchema
from ebl.transliteration.domain.atf import DEFAULT_ATF_PARSER_VERSION

MAX_PREVIEW_LINES = 5


def is_text_line(line: object) -> bool:
    return isinstance(line, Mapping) and line.get("type") == "TextLine"


def preview_line_of(
    index: int, line: dict, schema: TextLineSchema | None = None
) -> Dict[str, Any]:
    schema = schema or TextLineSchema()
    normalized = cast(dict, schema.dump(schema.load(line, unknown=EXCLUDE)))
    return {**normalized, "type": "TextLine", "index": index}


def matching_text_line_indices(
    lines: Sequence[dict], matching_lines: Sequence[int]
) -> List[int]:
    return sorted(
        {
            index
            for index in matching_lines
            if 0 <= index < len(lines) and is_text_line(lines[index])
        }
    )


def matching_line_preview_of_data(
    text: dict,
    matching_lines: Sequence[int],
    schema: TextLineSchema | None = None,
    *,
    prepare: Callable[[int, dict, TextLineSchema | None], dict] = preview_line_of,
) -> Dict[str, Any]:
    lines = text.get("lines") or []
    indices = matching_text_line_indices(lines, matching_lines)
    selected = [(index, lines[index]) for index in indices[:MAX_PREVIEW_LINES]]
    if selected and schema is None:
        schema = TextLineSchema()
    locations = locations_of_data(lines, [index for index, _ in selected])
    return {
        "lines": [
            {**prepare(index, line, schema), "location": locations[index]}
            for index, line in selected
        ],
        "totalMatchingLines": len(indices),
        "parserVersion": text.get("parser_version") or DEFAULT_ATF_PARSER_VERSION,
    }
