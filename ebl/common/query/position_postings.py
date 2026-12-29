from collections import defaultdict
from typing import Iterator, Sequence

from ebl.transliteration.domain.transliteration_query import LinePattern, as_pattern

Posting = dict[int, int]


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


class PositionPostings:
    def __init__(self) -> None:
        self._postings: dict[str, Posting] = defaultdict(dict)

    def add(self, row: int, tokens: Sequence[str]) -> None:
        for position, token in enumerate(tokens):
            for reading in token.split("/"):
                code = reading.rsplit("|", 1)[-1]
                hits = self._postings[code]
                hits[row] = hits.get(row, 0) | (1 << position)

    def matches(self, row: int, line: LinePattern, length: int) -> bool:
        valid = (1 << length) - 1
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
                at = ((-(at & -at)) & valid) << 1
            else:
                at = (at & self._postings.get(text, {}).get(row, 0)) << 1
        return bool(at)

    def rows(self, text: str) -> Posting:
        return self._postings.get(text, {})

    def _anchors(self, line: LinePattern) -> Iterator[list[Posting]]:
        branches: list[list[Posting]] = []
        for op, text in line:
            if op == "begin":
                branches = [[]]
            elif op == "or":
                branches.append([])
            elif op == "end":
                if all(branches):
                    yield [min(branch, key=len) for branch in branches]
                branches = []
            elif op == "sign" and branches:
                branches[-1].append(self.rows(text))
            elif op == "sign":
                yield [self.rows(text)]

    def anchor(
        self, lines: Sequence[LinePattern], row_count: int
    ) -> tuple[int, Sequence[int] | Posting]:
        best = row_count
        shift = 0
        selected: list[Posting] = []
        for i, line in enumerate(lines):
            for hits in self._anchors(line):
                size = sum(map(len, hits))
                if size < best:
                    best, shift, selected = size, i, hits
        if not selected:
            return 0, range(row_count)
        if len(selected) == 1:
            return shift, selected[0]
        return shift, sorted({row for posting in selected for row in posting})
