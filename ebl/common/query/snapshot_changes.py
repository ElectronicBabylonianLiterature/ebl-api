from dataclasses import dataclass, field
from typing import Optional

from pymongo.change_stream import CollectionChangeStream


@dataclass(frozen=True)
class SnapshotFields:
    indexed: frozenset[str]
    editable: frozenset[str]

    def affected(self, diff: dict) -> set[str] | None:
        paths = [
            *diff["updatedFields"],
            *diff["removedFields"],
            *(entry["field"] for entry in diff.get("truncatedArrays", [])),
        ]
        if not paths or diff.get("disambiguatedPaths"):
            return None
        fields = {path.split(".", 1)[0] for path in paths} & self.indexed
        return None if fields - self.editable else fields


@dataclass
class SnapshotChanges:
    keys: set[object] = field(default_factory=set)
    inserted: bool = False

    def _record(self, event: dict, fields: SnapshotFields) -> bool:
        kind = event["operationType"]
        if kind == "update":
            affected = fields.affected(event["updateDescription"])
            if affected is None:
                return False
            if not affected:
                return True
        elif kind not in ("insert", "delete"):
            return False
        self.inserted |= kind == "insert"
        self.keys.add(event["documentKey"]["_id"])
        return len(self.keys) <= 16

    @classmethod
    def read(
        cls, changes: CollectionChangeStream, fields: SnapshotFields | None
    ) -> Optional["SnapshotChanges"]:
        batch = cls()
        for _ in range(64):
            event = changes.try_next()
            if not changes.alive:
                return None
            if event is None:
                return batch
            if fields is None or not batch._record(event, fields):
                return None
        return None
