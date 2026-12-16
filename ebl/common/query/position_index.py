"""Inverted index over canonical lines. Each posting is a bit per sign position."""

from collections import defaultdict
from typing import Sequence

from ebl.transliteration.domain.transliteration_query import LinePattern, as_pattern
from ebl.common.query.sign_positions import mandatory_signs


def indexed_pattern(query: dict) -> tuple[LinePattern, ...]:
    if (
        "limit" not in query
        or query.get("count", "exact") != "exact"
        or set(query) - {"limit", "offset", "count", "transliteration", "lemmaOperator"}
    ):
        return ()
    lines = tuple(as_pattern(line) for line in query.get("transliteration", ()))
    if not all(lines) or any(
        step.op == "sign" and (not step.text or any(c in step.text for c in "/| \n"))
        for line in lines
        for step in line
    ):
        return ()
    return lines


class PositionIndex:
    def __init__(self) -> None:
        self.documents: list[dict] = []
        self.locations: list = []
        self._postings: dict[str, dict[int, int]] = defaultdict(dict)
        self._document: list[int] = []
        self._end: list[int] = []
        self._length: list[int] = []
        self._nonempty: dict[int, list[int]] = defaultdict(list)

    def add_stream(self, document: int, stream: str, locations: Sequence) -> None:
        rows = stream.split("\n")
        end = len(self.locations) + len(rows)
        for n, line in enumerate(rows):
            row = len(self.locations)
            self.locations.append(locations[n] if n < len(locations) else None)
            self._document.append(document)
            self._end.append(end)
            tokens = [t for t in line.split(" ") if t]
            if len(tokens) > 4096:
                raise ValueError("Oversized sign line")
            self._length.append(len(tokens))
            if tokens:
                self._nonempty[document].append(row)
            for position, token in enumerate(tokens):
                for reading in token.split("/"):
                    code = reading.rsplit("|", 1)[-1]
                    hits = self._postings[code]
                    hits[row] = hits.get(row, 0) | (1 << position)

    def _matches(self, row: int, line: LinePattern) -> bool:
        valid = (1 << self._length[row]) - 1
        at = valid
        start = union = 0
        for op, text in line:
            if op == "begin":
                start, union = at, 0
            elif op == "or":
                union |= at
                at = start
            elif op == "end":
                at |= union
            elif op == "any":
                at = (at & valid) << 1
            elif op == "plus":
                # All positions after the lowest reachable bit are possible.
                at = ((-(at & -at)) & valid) << 1
            else:
                at = (at & self._postings.get(text, {}).get(row, 0)) << 1
        return bool(at)

    def starts(self, lines: Sequence[LinePattern]) -> dict[int, list[int]]:
        if len(lines) == len(lines[0]) == 1 and lines[0][0].op in ("any", "plus"):
            return self._nonempty

        anchors = [
            (i, self._postings.get(code, {}))
            for i, line in enumerate(lines)
            for code in mandatory_signs([line])
        ]
        anchors.sort(key=lambda pair: len(pair[1]))
        shift, candidates = anchors[0] if anchors else (0, range(len(self.locations)))
        single = bool(anchors) and len(lines) == len(lines[0]) == 1
        matches: dict[int, list[int]] = defaultdict(list)
        for row in candidates:
            first = row - shift
            if first < 0 or first + len(lines) > self._end[first]:
                continue
            if not single:
                if any(first + i not in postings for i, postings in anchors[1:]):
                    continue
                if not all(
                    self._matches(first + i, pattern) for i, pattern in enumerate(lines)
                ):
                    continue
            matches[self._document[first]].append(first)
        return matches

    def expand(self, starts: list[int], width: int) -> list:
        return [
            self.locations[row + i]
            for row in starts
            for i in range(width)
            if self.locations[row + i] is not None
        ]
