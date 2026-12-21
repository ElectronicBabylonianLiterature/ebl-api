"""Inverted index over canonical lines. Each posting is a bit per sign position."""

from collections import defaultdict
from copy import copy
from typing import Iterator, Optional, Sequence

from ebl.common.query.position_postings import (
    PositionPostings,
    indexed_pattern as indexed_pattern,
)
from ebl.transliteration.domain.transliteration_query import LinePattern


class PositionIndex:
    def __init__(self) -> None:
        self.documents: list[dict] = []
        self.keys: list[object] = []
        self.order: dict[object, tuple] = {}
        self._changes: dict[object, Optional["PositionIndex"]] = {}
        self.locations: list = []
        self._postings = PositionPostings()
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
            self._postings.add(row, tokens)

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
            (0, self._postings.rows(lines[0][0].text))
            if single
            else self._postings.anchor(lines, len(self.locations))
        )
        minimum = [
            (
                sum(step.op in ("sign", "any", "plus") for step in line)
                if all(step.op != "begin" for step in line)
                else 1
            )
            for line in lines
        ]
        matches: dict[int, list[int]] = defaultdict(list)
        for row in candidates:
            first = row - shift
            if first < 0 or first + len(lines) > self._end[first]:
                continue
            if not single and not all(
                self._length[first + i] >= minimum[i]
                and self._postings.matches(first + i, pattern, self._length[first + i])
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
