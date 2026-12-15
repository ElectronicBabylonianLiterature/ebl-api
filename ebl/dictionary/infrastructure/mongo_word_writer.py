from functools import cached_property
from typing import Callable, TypeVar
from unicodedata import normalize

from pymongo.client_session import ClientSession
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError
from pymongo.write_concern import WriteConcern

from ebl.changelog import Changelog
from ebl.dictionary.domain.word import WordId
from ebl.dictionary.infrastructure.word_spelling_indexes import (
    SPELLING_COLLATION,
    spelling_query,
)
from ebl.errors import ConflictError, DataError, DuplicateError
from ebl.mongo_collection import MongoCollection, Session
from ebl.mongo_transaction import run_in_transaction, supports_transactions

Result = TypeVar("Result")


def _spellings(word: dict) -> set[tuple[str, str]]:
    return {
        (normalize("NFC", spelling), word["homonym"])
        for spelling in (" ".join(word.get("lemma") or []), word.get("legacyLemma"))
        if spelling
    }


class MongoWordWriter:
    def __init__(self, database: Database, collection: str) -> None:
        self._client = database.client
        self._name = collection
        self._words = MongoCollection(database, collection)
        self._changelog = Changelog(database)
        self._locks = database.get_collection(
            "dictionaryWriteLocks", write_concern=WriteConcern("majority")
        )
        self._lock_initialized = False

    @cached_property
    def _transactional(self) -> bool:
        return supports_transactions(self._client)

    def _initialize_lock(self, lock: dict) -> DuplicateKeyError | None:
        try:
            self._locks.update_one(lock, {"$setOnInsert": {"revision": 0}}, upsert=True)
        except DuplicateKeyError as error:
            return error
        self._lock_initialized = True
        return None

    def _write(
        self, operation: Callable[[Session], Result], requires_transaction: bool = False
    ) -> Result:
        if not self._transactional:
            if requires_transaction:
                raise DataError(
                    "Personal name correction requires transactional storage."
                )
            return operation(None)

        lock = {"_id": "spelling"}
        lock_creation_error = (
            None if self._lock_initialized else self._initialize_lock(lock)
        )

        def write_locked(session: ClientSession) -> Result:
            result = self._locks.update_one(
                lock, {"$inc": {"revision": 1}}, session=session
            )
            if result.matched_count != 1:
                self._lock_initialized = False
                raise ConflictError(
                    "Dictionary write lock unavailable. Retry the edit."
                ) from lock_creation_error
            return operation(session)

        return run_in_transaction(self._client, write_locked)

    def _ensure_available(
        self, spellings: set[tuple[str, str]], word_id: str, session: Session
    ) -> None:
        for spelling, homonym in spellings:
            words = self._words.find_many(
                spelling_query(spelling, homonym),
                {"_id": 1},
                collation=SPELLING_COLLATION,
                session=session,
            )
            if any(word["_id"] != word_id for word in words):
                raise DuplicateError(
                    "A dictionary entry with this spelling already exists."
                )

    def create_proper_noun(self, word: dict) -> WordId:
        def create(session: Session) -> WordId:
            self._ensure_available(_spellings(word), word["_id"], session)
            return self._words.insert_one(word, session)

        return self._write(create)

    def save_word(
        self, old_word: dict, word: dict, user_profile: dict, correction: bool
    ) -> dict:
        def save(session: Session) -> dict:
            if self._words.find_one_by_id(word["_id"], session) != old_word:
                raise ConflictError(
                    "The dictionary entry changed. Reload it before editing it."
                )
            introduced_spellings = _spellings(word) - _spellings(old_word)
            if correction:
                introduced_spellings.add((word["lemma"][0], word["homonym"]))
            self._ensure_available(introduced_spellings, word["_id"], session)
            self._changelog.create(self._name, user_profile, old_word, word, session)
            self._words.update_one_by_id(word["_id"], {"$set": word}, session)
            return word

        return self._write(save, requires_transaction=correction)
