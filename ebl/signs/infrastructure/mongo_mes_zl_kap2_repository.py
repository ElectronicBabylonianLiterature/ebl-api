import re
from typing import Any, Mapping, Sequence, Union, cast

from pymongo.database import Database

from ebl.mongo_collection import MongoCollection
from ebl.signs.application.mes_zl_kap2_repository import MesZlKap2Repository
from ebl.signs.domain.mes_zl_kap2 import MesZlKap2Entry
from ebl.signs.infrastructure.mes_zl_kap2_schemas import MesZlKap2DocumentSchema

COLLECTION = "meszl_kap2"
DIGITS = re.compile(r"(\d+)")


def load_entry(document: Mapping[str, Any]) -> MesZlKap2Entry:
    return cast(MesZlKap2Entry, MesZlKap2DocumentSchema().load(document))


def natural_key(number: str) -> list[Union[int, str]]:
    return [
        int(part) if index % 2 else part
        for index, part in enumerate(DIGITS.split(number))
    ]


class MongoMesZlKap2Repository(MesZlKap2Repository):
    def __init__(self, database: Database) -> None:
        self._collection = MongoCollection(database, COLLECTION)
        self._collection.create_index("aliases")
        self._collection.create_index("signs")

    def find_by_numbers(self, numbers: Sequence[str]) -> Sequence[MesZlKap2Entry]:
        keys = list(dict.fromkeys(numbers))
        if not keys:
            return []
        by_number: dict[str, MesZlKap2Entry] = {}
        by_alias: dict[str, MesZlKap2Entry] = {}
        for document in self._collection.find_many(
            {"$or": [{"_id": {"$in": keys}}, {"aliases": {"$in": keys}}]},
            sort=[("_id", 1)],
        ):
            entry = load_entry(document)
            by_number[entry.number] = entry
            for alias in document["aliases"]:
                by_alias.setdefault(alias, entry)
        entries_by_key = {**by_alias, **by_number}
        unique: dict[str, MesZlKap2Entry] = {}
        for key in keys:
            if key in entries_by_key:
                unique.setdefault(entries_by_key[key].number, entries_by_key[key])
        return list(unique.values())

    def find_by_sign(
        self, sign_name: str, numbers: Sequence[str]
    ) -> Sequence[MesZlKap2Entry]:
        entries = list(self.find_by_numbers(numbers))
        if not sign_name:
            return entries
        found = {entry.number for entry in entries}
        named = [
            entry
            for entry in map(
                load_entry, self._collection.find_many({"signs": sign_name})
            )
            if entry.number not in found
        ]
        return entries + sorted(named, key=lambda entry: natural_key(entry.number))
