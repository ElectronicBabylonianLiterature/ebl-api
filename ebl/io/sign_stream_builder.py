from typing import Callable, NamedTuple, cast

from marshmallow import EXCLUDE
from pymongo.database import Database

from ebl.corpus.application.signs_updater import SignsUpdater
from ebl.corpus.domain.chapter import Chapter
from ebl.corpus.infrastructure.mongo_text_repository_base import REVISION_FIELD
from ebl.corpus.infrastructure.stored_manuscript_schemas import StoredChapterSchema
from ebl.errors import DataError
from ebl.fragmentarium.application.transliteration_update_factory import (
    TransliterationUpdateFactory,
)
from ebl.fragmentarium.infrastructure.canonical_signs import (
    FIELD,
    REVISION,
    VERSION,
    stored_with_signs,
)
from ebl.provenance.application.provenance_service import ProvenanceService
from ebl.provenance.infrastructure.mongo_provenance_repository import (
    MongoProvenanceRepository,
)
from ebl.signs.infrastructure.memoizing_sign_repository import MemoizingSignRepository
from ebl.signs.infrastructure.mongo_sign_repository import MongoSignRepository
from ebl.transliteration.application.text_schema import TextSchema
from ebl.transliteration.domain.text import Text
from ebl.transliteration.infrastructure.collections import FRAGMENTS_COLLECTION


class StreamSource(NamedTuple):
    projection: dict | None
    fields: tuple[str, ...]
    derive: Callable[[dict], dict]


class StreamBuilder:
    def __init__(self, database: Database) -> None:
        signs = MongoSignRepository(database)
        self._fragments = TransliterationUpdateFactory(MemoizingSignRepository(signs))
        self._text = TextSchema(unknown=EXCLUDE)
        self._chapters = SignsUpdater(signs)
        self._chapter = StoredChapterSchema(
            unknown=EXCLUDE,
            context={
                "provenance_service": ProvenanceService(
                    MongoProvenanceRepository(database)
                )
            },
        )

    def fragment(self, document: dict) -> dict:
        if document["newerVersion"]:
            raise DataError("Cannot downgrade newer canonical postings.")
        if "text" not in document and document.get("signs") in (None, ""):
            return {}
        text = cast(Text, self._text.load(document["text"]))
        stream = self._fragments.create_from_text(text).signs
        if not text.text_lines and document.get("signs"):
            raise DataError("Refusing to clear a stream without source text lines.")
        return stored_with_signs({"signs": stream})

    def chapter(self, document: dict) -> dict:
        chapter = cast(Chapter, self._chapter.load({**document, "signs": []}))
        updated = self._chapters.update(chapter)
        if updated.invalid_lines:
            raise DataError("Unresolved manuscript readings.")
        old = document.get("signs") or []
        if isinstance(old, list):
            if any(
                stream and (i >= len(updated.signs) or not updated.signs[i])
                for i, stream in enumerate(old)
            ):
                raise DataError(
                    "Refusing to clear a manuscript stream without source lines."
                )
        elif not any(updated.signs):
            raise DataError("Refusing to clear a malformed manuscript stream.")
        return {"signs": list(updated.signs)}

    def source(self, target: str) -> StreamSource:
        if target != FRAGMENTS_COLLECTION:
            return StreamSource(
                None, ("lines", "manuscripts", "signs", REVISION_FIELD), self.chapter
            )
        version = "$" + FIELD + ".version"
        projection = {
            "text": 1,
            "signs": 1,
            FIELD: 1,
            REVISION: 1,
            "newerVersion": {
                "$and": [{"$isNumber": version}, {"$gt": [version, VERSION]}]
            },
        }
        return StreamSource(
            projection, ("text", "signs", FIELD, REVISION), self.fragment
        )
