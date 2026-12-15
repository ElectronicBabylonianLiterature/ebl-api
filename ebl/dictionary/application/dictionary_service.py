from typing import Any, Optional, Sequence
from urllib.parse import parse_qsl
from unicodedata import normalize
from ebl.bibliography.application.bibliography_repository import BibliographyRepository
from ebl.bibliography.application.reference_documents import (
    bibliography_documents_by_lookup,
    hydrate_reference_documents,
)
from ebl.errors import ConflictError, DataError
from ebl.dictionary.application.pronunciation_repository import (
    PronunciationRepository,
)
from ebl.dictionary.application.word_repository import WordRepository
from ebl.dictionary.domain.word import WordId
from ebl.users.domain.user import User
from ebl.common.query.query_collation import make_query_params


COLLECTION = "words"
SPELLING_REVISION = "spellingRevision"
SPELLING_FIELDS = ("lemma", "legacyLemma", "homonym", "guideWord", "forms")


FIND_MANY_BATCH_SIZE = 200


def _batch(ids: list[str], offset: int) -> list[str]:
    end = offset + FIND_MANY_BATCH_SIZE
    return ids[offset:end]


def _is_personal_name(word: dict) -> bool:
    return any("PN" in (word.get(field) or []) for field in ("namedEntityTags", "pos"))


def _parse_vowel_class_value(value: str) -> tuple[str, ...]:
    parts = tuple(
        vowel.strip() for vowel in value.replace(",", "/").split("/") if vowel.strip()
    )
    return parts


def _parse_origin_value(value: str) -> list[str]:
    if "," in value:
        return value.split(",")
    return [value]


def _collect_parsed_params(
    parsed_params: list[tuple[str, str]],
) -> tuple[list[tuple[str, ...]], list[str], dict[str, str]]:
    vowel_class_values: list[tuple[str, ...]] = []
    origin_values: list[str] = []
    other_params: dict[str, str] = {}
    for key, value in parsed_params:
        if key == "vowelClass":
            parts = _parse_vowel_class_value(value)
            if parts:
                vowel_class_values.append(parts)
        elif key == "origin":
            origin_values.extend(_parse_origin_value(value))
        elif key == "query":
            other_params["word"] = value
        else:
            other_params[key] = value
    return vowel_class_values, origin_values, other_params


def _build_search_result(
    vowel_class_values: list[tuple[str, ...]],
    origin_values: list[str],
    other_params: dict[str, str],
) -> dict[str, Any]:
    result: dict[str, Any] = {
        param.field: param for param in make_query_params(other_params) if param.value
    }
    if vowel_class_values:
        result["vowel_class"] = vowel_class_values
    if result:
        result["origin"] = origin_values if origin_values else []
    return result


def get_search_params(query: str) -> dict[str, Any]:
    parsed_params = parse_qsl(query)
    vowel_class_values, origin_values, other_params = _collect_parsed_params(
        parsed_params
    )
    return _build_search_result(vowel_class_values, origin_values, other_params)


class Dictionary:
    def __init__(
        self,
        repository: WordRepository,
        pronunciations: Optional[PronunciationRepository] = None,
        bibliography: Optional[BibliographyRepository] = None,
    ):
        self._repository = repository
        self._pronunciations = pronunciations
        self._bibliography = bibliography

    def _with_reference_documents(self, word):
        if self._bibliography is not None and word.get("references"):
            word = {
                **word,
                "references": [dict(reference) for reference in word["references"]],
            }
            hydrate_reference_documents([word], self._bibliography)
        return word

    def _canonical_references(self, references: Sequence[dict]) -> list[dict]:
        stripped = [
            {key: value for key, value in reference.items() if key != "document"}
            for reference in references
        ]
        if self._bibliography is None or not stripped:
            return stripped
        documents = bibliography_documents_by_lookup(
            [reference["id"] for reference in stripped], self._bibliography
        )
        unknown = [ref["id"] for ref in stripped if ref["id"] not in documents]
        if unknown:
            raise DataError(f"Unknown bibliography entries: {', '.join(unknown)}.")
        return [
            {**reference, "id": documents[reference["id"]]["id"]}
            for reference in stripped
        ]

    def _forget_pronunciation_if_renamed(self, old_word: dict, new_word: dict) -> None:
        if self._pronunciations is not None and old_word.get("lemma") != new_word.get(
            "lemma"
        ):
            self._pronunciations.delete(old_word["_id"])

    def create(self, word) -> WordId:
        return self._repository.create(word)

    def create_proper_noun(self, lemma: str, named_entity_tags: list[str]) -> WordId:
        lemma = normalize("NFC", lemma.strip())
        if not lemma:
            raise DataError("A proper noun lemma must not be blank.")
        return self._repository.create_proper_noun(lemma, named_entity_tags)

    def find(self, id_):
        return self._with_reference_documents(self._repository.query_by_id(id_))

    def find_many(self, lemmas: Sequence[str]) -> Sequence:
        ids = list(dict.fromkeys(lemmas))
        return [
            word
            for offset in range(0, len(ids), FIND_MANY_BATCH_SIZE)
            for word in self._repository.query_by_ids(_batch(ids, offset))
        ]

    def search(self, query: str) -> Sequence:
        params = get_search_params(query)
        return self._repository.query_by_lemma_meaning_root_vowels(
            word=params.get("word"),
            meaning=params.get("meaning"),
            root=params.get("root"),
            vowel_class=params.get("vowel_class"),
            origin=params.get("origin"),
        )

    def search_lemma(self, lemma: str) -> Sequence:
        return self._repository.query_by_lemma_prefix(lemma)

    def list_all_words(self) -> Sequence[str]:
        return self._repository.list_all_words()

    def update(self, word: dict, user: User) -> dict:
        if "references" in word:
            word = {
                **word,
                "references": self._canonical_references(word["references"]),
            }
        old_word = self._repository.query_by_id(word["_id"])
        if word.get(SPELLING_REVISION) != old_word.get(SPELLING_REVISION):
            raise ConflictError(
                "The dictionary spelling changed. Reload the entry before editing it."
            )
        updated_word = {**old_word, **word}
        if updated_word.get("lemma") != old_word.get("lemma"):
            updated_word["lemma"] = [
                normalize("NFC", part) for part in updated_word["lemma"]
            ]
        for field in ("legacyLemma", "guideWord"):
            if updated_word.get(field) != old_word.get(field):
                updated_word[field] = normalize("NFC", updated_word[field])
        if any(
            updated_word.get(field) != old_word.get(field) for field in SPELLING_FIELDS
        ):
            updated_word[SPELLING_REVISION] = old_word.get(SPELLING_REVISION, 0) + 1
        saved = self._repository.save_word(old_word, updated_word, user.profile)
        self._forget_pronunciation_if_renamed(old_word, saved)
        return self._with_reference_documents(saved)

    def correct_proper_noun(
        self, word_id: str, expected_lemma: str, lemma: str, user: User
    ) -> dict:
        old_word = self._repository.query_by_id(WordId(word_id))
        if not _is_personal_name(old_word):
            raise DataError(
                "Only personal-name dictionary entries can be corrected here."
            )
        old_lemma = old_word.get("lemma")
        if old_lemma != [expected_lemma]:
            raise ConflictError(
                "The dictionary entry changed. Reload it before correcting it."
            )
        lemma = normalize("NFC", lemma.strip())
        if not lemma:
            raise DataError("A personal name must not be blank.")
        if old_lemma == [lemma]:
            return old_word
        changes: dict[str, Any] = {
            "lemma": [lemma],
            SPELLING_REVISION: old_word.get(SPELLING_REVISION, 0) + 1,
        }
        if old_word.get("guideWord") == expected_lemma:
            changes["guideWord"] = lemma
        updated_word = {**old_word, **changes}
        saved = self._repository.save_word(
            old_word, updated_word, user.profile, correction=True
        )
        self._forget_pronunciation_if_renamed(old_word, saved)
        return self._with_reference_documents(saved)
