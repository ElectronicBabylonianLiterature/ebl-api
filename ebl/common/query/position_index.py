"""Inverted index over canonical lines. Each posting is a bit per sign position."""

from collections import defaultdict
from copy import copy
from typing import Iterator, Optional, Sequence

from ebl.transliteration.domain.transliteration_query import LinePattern, as_pattern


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
        self.keys: list[object] = []
        self.order: dict[object, tuple] = {}
        # A missing replacement suppresses a deleted or no-longer-visible
        # document in the immutable base. Never renumber posting lists.
        self._changes: dict[object, Optional["PositionIndex"]] = {}
        self.locations: list = []
        self._postings: dict[str, dict[int, int]] = defaultdict(dict)
        self._document: list[int] = []
        self._end: list[int] = []
        self._length: list[int] = []
        self._nonempty: dict[int, list[int]] = defaultdict(list)

    def add_stream(
        self,
        document: int,
        stream: str,
        locations: Sequence,
        *,
        mapped_only: bool = False,
    ) -> None:
        rows = stream.split("\n")
        if mapped_only:
            rows = rows[: len(locations)]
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

    def _anchor(
        self, lines: Sequence[LinePattern]
    ) -> tuple[int, Sequence[int] | dict[int, int]]:
        # Within a choice, each branch must supply a literal. Its rarest
        # literal is enough for the union. A wildcard-only branch forbids
        # narrowing by that choice. Verify the complete program afterwards.
        best = len(self.locations)
        shift = 0
        selected: list[dict[int, int]] = []
        for i, line in enumerate(lines):
            branches: list[list[str]] = []
            for op, text in line:
                if op == "begin":
                    branches = [[]]
                elif op == "or":
                    branches.append([])
                elif op == "end":
                    if all(branches):
                        hits = [
                            min((self._postings.get(t, {}) for t in branch), key=len)
                            for branch in branches
                        ]
                        size = sum(map(len, hits))
                        if size < best:
                            best, shift, selected = size, i, hits
                    branches = []
                elif op == "sign":
                    if branches:
                        branches[-1].append(text)
                    else:
                        posting = self._postings.get(text, {})
                        if len(posting) < best:
                            best, shift, selected = len(posting), i, [posting]
        if not selected:
            return 0, range(len(self.locations))
        if len(selected) == 1:
            return shift, selected[0]
        return shift, sorted({row for posting in selected for row in posting})

    def starts(self, lines: Sequence[LinePattern]) -> dict[int, list[int]]:
        if len(lines) == 1 and all(step.op in ("any", "plus") for step in lines[0]):
            width = len(lines[0])
            if width == 1:
                return self._nonempty
            return {
                doc: viable
                for doc, rows in self._nonempty.items()
                if (viable := [row for row in rows if self._length[row] >= width])
            }
        single = len(lines) == len(lines[0]) == 1 and lines[0][0].op == "sign"
        shift, candidates = (
            (0, self._postings.get(lines[0][0].text, {}))
            if single
            else self._anchor(lines)
        )
        minimum = [
            sum(step.op in ("sign", "any", "plus") for step in line)
            if all(step.op != "begin" for step in line)
            else 1
            for line in lines
        ]
        matches: dict[int, list[int]] = defaultdict(list)
        for row in candidates:
            first = row - shift
            if first < 0 or first + len(lines) > self._end[first]:
                continue
            if not single and not all(
                self._length[first + i] >= minimum[i]
                and self._matches(first + i, pattern)
                for i, pattern in enumerate(lines)
            ):
                continue
            matches[self._document[first]].append(first)
        return matches

    def updated(
        self,
        patch: "PositionIndex",
        keys: set,
        *,
        order: dict[object, tuple] | None = None,
    ) -> Optional["PositionIndex"]:
        """Publish the latest state of these IDs without mutating earlier readers."""
        present = set(patch.keys)
        if not present <= keys:
            return None
        changes = self._changes.copy()
        for key in keys:
            if key in present:
                changes[key] = patch
            elif key in self.order:
                changes[key] = None
        # Count all retained rows in partially superseded patches as well
        # as tombstones. Compact via a fresh build when the budget is spent.
        retained = {part for part in changes.values() if part is not None}
        limit = min(256, max(16, len(self.documents) // 4))
        if (
            len(changes) > limit
            or sum(len(part.documents) for part in retained) > limit
        ):
            return None
        result = copy(self)
        result._changes = changes
        removed = (keys - present) & self.order.keys()
        if order is not None:
            if order.keys() != (self.order.keys() - removed) | present:
                return None
            result.order = order
        elif removed or any(self.order.get(k) != v for k, v in patch.order.items()):
            result.order = {**self.order, **patch.order}
            for key in removed:
                del result.order[key]
        if not present <= result.order.keys():
            return None
        return result

    def matching_documents(
        self, lines: Sequence[LinePattern]
    ) -> Iterator[tuple[tuple, "PositionIndex", dict, list[int]]]:
        for part in (self, *{p for p in self._changes.values() if p is not None}):
            for i, rows in part.starts(lines).items():
                key = part.keys[i]
                if self._changes.get(key, self) is part:
                    yield self.order[key], part, part.documents[i], rows

    def iter_locations(self, starts: list[int], width: int) -> Iterator:
        for row in starts:
            for i in range(width):
                location = self.locations[row + i]
                if location is not None:
                    yield location

    def expand(self, starts: list[int], width: int) -> list:
        return list(self.iter_locations(starts, width))
