import re
from functools import lru_cache
from typing import Callable, Sequence

from ebl.dictionary.domain.word_query import WordQuery
from ebl.dictionary.domain.word_search_pattern import (
    PYTHON_LETTER,
    meaning_pattern,
    meaning_words,
    regex_options,
    word_pattern,
)
from ebl.dictionary.infrastructure.akkadian_sort import akkadian_sort_key

cached_sort_key = lru_cache(maxsize=65536)(
    lambda word_id: tuple(akkadian_sort_key(word_id))
)
Rank = Callable[[dict], tuple[int, int]]


def _compile(pattern: str, text: str) -> re.Pattern:
    return re.compile(pattern, re.IGNORECASE if regex_options(text) else 0)


def _rank_word(word: str) -> Rank:
    pattern = _compile(word_pattern(word), word)

    def rank(entry: dict) -> tuple[int, int]:
        lemma = " ".join(entry["lemma"])
        if pattern.fullmatch(lemma):
            return 0, int(lemma.casefold() != word.casefold())
        forms = (" ".join(form["lemma"]) for form in entry["forms"])
        return (1 if any(pattern.fullmatch(form) for form in forms) else 2), 0

    return rank


def _rank_meaning(meaning: str) -> Rank:
    words = meaning_words(meaning, PYTHON_LETTER)
    whole = _compile(rf"(?:to )?(?:be |become )?(?:{words})", meaning)
    part = _compile(meaning_pattern(meaning, PYTHON_LETTER), meaning)

    def rank(entry: dict) -> tuple[int, int]:
        guide_word = entry["guideWord"]
        if whole.fullmatch(guide_word):
            return 0, -entry["referenceCount"]
        return (1 if part.search(guide_word) else 2), 0

    return rank


def sort_words(entries: Sequence[dict], query: WordQuery) -> list[dict]:
    """The word itself first, as typed, then the Akkadian alphabet."""
    ranks = [
        *([_rank_word(query.word)] if query.word else []),
        *([_rank_meaning(query.meaning)] if query.meaning else []),
    ]
    return sorted(
        entries,
        key=lambda entry: (
            tuple(rank(entry) for rank in ranks),
            cached_sort_key(entry["_id"]),
            entry["_id"],
        ),
    )
