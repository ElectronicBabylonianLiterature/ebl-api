from typing import Any, Dict, Iterable, List, Mapping, Tuple
from bson.code import Code
from ebl.corpus.domain.chapter import searchable_signs
from ebl.transliteration.domain.transliteration_query import TransliterationQuery


def filter_query_by_transliteration(
    query: TransliterationQuery, cursor: Iterable[Dict[str, Any]]
) -> List:
    _cursor = []
    for chapter in cursor:
        # Preserve positional holes while keeping the legacy schema loadable.
        chapter["signs"] = [
            signs if isinstance(signs, str) and not isinstance(signs, Code) else None
            for signs in chapter["signs"]
        ]
        manuscript_matches = find_manuscript_matches(query, chapter)
        text_lines, colophon_lines = find_chapter_query_lines(
            manuscript_matches, chapter["lines"]
        )
        chapter["lines"] = sorted(
            text_lines, key=lambda line: chapter["lines"].index(line)
        )
        chapter["isFilteredQuery"] = True
        chapter["colophonLinesInQuery"] = {"colophonLinesInQuery": colophon_lines}
        _cursor.append(chapter)
    return _cursor


def find_manuscript_matches(query: TransliterationQuery, chapter: Mapping) -> List:
    results = []
    for idx, signs in enumerate(chapter["signs"]):
        if signs is None or idx >= len(chapter["manuscripts"]):
            continue
        manuscript = chapter["manuscripts"][idx]
        unplaced = (manuscript.get("unplacedLines") or {}).get("lines") or []
        count = sum(line.get("type") == "TextLine" for line in unplaced)
        matches = query.match(searchable_signs(signs, count))
        if matches:
            results.append(
                (
                    manuscript["id"],
                    dict.fromkeys(matches),
                    get_line_indexes(chapter, idx),
                )
            )
    return results


def get_line_indexes(chapter: Mapping, idx: int) -> List:
    # Several manuscript entries may share one literary line. Deduplication
    # belongs after lookup, otherwise subsequent matches move to a later line.
    return [
        line_idx
        for line_idx, manuscript in get_all_line_manuscript_indexes(chapter)
        if manuscript["manuscriptId"] == chapter["manuscripts"][idx]["id"]
        and manuscript["line"]["type"] == "TextLine"
    ]


def get_all_line_manuscript_indexes(chapter: Mapping) -> List:
    return [
        (lineIdx, manuscript)
        for lineIdx, line in enumerate(chapter["lines"])
        for variant in line["variants"]
        for manuscript in variant["manuscripts"]
    ]


def find_chapter_query_lines(
    manuscript_matches: List, chapter_lines: List
) -> Tuple[List, Dict[str, List[int]]]:
    text_lines: List[Dict[str, Any]] = []
    colophon_lines: Dict[str, List[int]] = {}
    for manuscript_id, matches, lines_idxs_in_manuscript in manuscript_matches:
        for match in matches:
            text_lines, colophon_lines = find_lines_in_range(
                match,
                (manuscript_id, lines_idxs_in_manuscript, chapter_lines),
                text_lines,
                colophon_lines,
            )
    return text_lines, colophon_lines


def find_lines_in_range(
    match: tuple,
    lines_info: tuple,
    text_lines: List,
    colophon_lines: Dict[str, List[int]],
) -> Tuple[List, Dict[str, List[int]]]:
    start, end = match
    manuscript_id, lines_idxs_in_manuscript, chapter_lines = lines_info
    manuscript_text_lines_length = len(lines_idxs_in_manuscript)
    for manuscript_line_idx in range(start, end + 1):
        text_lines, colophon_lines = collect_matching_lines(
            (
                manuscript_id,
                manuscript_line_idx,
                manuscript_text_lines_length,
                lines_idxs_in_manuscript,
                chapter_lines,
            ),
            text_lines,
            colophon_lines,
        )
    return text_lines, colophon_lines


def collect_matching_lines(
    lines_info: tuple, text_lines: List, colophon_lines: Dict[str, List[int]]
) -> Tuple[List, Dict[str, List[int]]]:
    (
        manuscript_id,
        manuscript_line_idx,
        manuscript_text_lines_length,
        lines_idxs_in_manuscript,
        chapter_lines,
    ) = lines_info
    if manuscript_line_idx < manuscript_text_lines_length:
        line_idx = lines_idxs_in_manuscript[manuscript_line_idx]
        line = chapter_lines[line_idx]
        if line not in text_lines:
            text_lines.append(line)
    else:
        colophon_lines.setdefault(str(manuscript_id), []).append(
            manuscript_line_idx - manuscript_text_lines_length
        )
    return text_lines, colophon_lines
