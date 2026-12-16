"""Bounded process-local cache of normalized preview lines, shared across queries."""

from collections import OrderedDict
from hashlib import sha256
from threading import Lock

from bson import BSON

from ebl.fragmentarium.application.fragment_query_preview import preview_line_of
from ebl.transliteration.application.line_schemas import TextLineSchema


class PreparedLines:
    def __init__(self, budget: int = 32 * 1024 * 1024):
        self._budget = budget
        self._size = 0
        self._lock = Lock()
        self._lines: OrderedDict[bytes, BSON] = OrderedDict()

    def __call__(self, index: int, line: dict, schema: TextLineSchema | None) -> dict:
        # Content includes flags, lemmas, labels and token annotations. A sign
        # revision alone would miss changes that leave the sign stream intact.
        key = sha256(BSON.encode(line)).digest()
        with self._lock:
            if key in self._lines:
                self._lines.move_to_end(key)
                return {**self._lines[key].decode(), "index": index}

        normalized = preview_line_of(index, line, schema)
        prepared = BSON.encode({k: v for k, v in normalized.items() if k != "index"})
        with self._lock:
            if key not in self._lines and len(prepared) <= self._budget:
                self._lines[key] = prepared
                self._size += len(prepared)
                while self._size > self._budget:
                    self._size -= len(self._lines.popitem(last=False)[1])
        return normalized
