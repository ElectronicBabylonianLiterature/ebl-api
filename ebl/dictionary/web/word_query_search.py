from enum import Enum
from typing import TypeVar

import falcon

from ebl.dictionary.application.dictionary_service import Dictionary
from ebl.dictionary.domain.word_query import (
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    AttestedPeriod,
    WordClass,
    WordQuery,
    WordSource,
)
from ebl.errors import DataError

TEXT_PARAMETERS = ("word", "meaning", "root", "pattern", "ending")
PARAMETERS = {
    *TEXT_PARAMETERS,
    "vowelClass",
    "pos",
    "source",
    "period",
    "offset",
    "limit",
}
MAX_TEXT_LENGTH = 200
EnumType = TypeVar("EnumType", bound=Enum)


def _text(req: falcon.Request, name: str) -> str:
    value = req.get_param(name, default="").strip()
    if len(value) > MAX_TEXT_LENGTH:
        raise DataError(f"{name} must not be longer than {MAX_TEXT_LENGTH} characters.")
    return value


def _values(
    req: falcon.Request, name: str, enum: type[EnumType], default: frozenset[EnumType]
) -> frozenset[EnumType]:
    values = req.get_param_as_list(name)
    if values is None:
        return default
    try:
        return frozenset(enum(value) for value in values)
    except ValueError as error:
        raise DataError(f"Invalid {name}: {error}.") from error


def _vowel_classes(req: falcon.Request) -> tuple[tuple[str, ...], ...]:
    return tuple(
        tuple(vowel.strip() for vowel in value.split("/"))
        for value in req.get_param_as_list("vowelClass", default=[])
    )


def parse_word_query(req: falcon.Request) -> WordQuery:
    unknown = req.params.keys() - PARAMETERS
    if unknown:
        raise DataError(f"Invalid parameters {sorted(unknown)}.")
    default = WordQuery()
    return WordQuery(
        **{name: _text(req, name) for name in TEXT_PARAMETERS},
        vowel_classes=_vowel_classes(req),
        word_classes=_values(req, "pos", WordClass, default.word_classes),
        sources=_values(req, "source", WordSource, default.sources),
        periods=_values(req, "period", AttestedPeriod, default.periods),
        offset=req.get_param_as_int("offset", min_value=0, default=0),
        limit=req.get_param_as_int(
            "limit", min_value=1, max_value=MAX_PAGE_SIZE, default=DEFAULT_PAGE_SIZE
        ),
    )


class WordQueryResource:
    def __init__(self, dictionary: Dictionary) -> None:
        self._dictionary = dictionary

    def on_get(self, req: falcon.Request, resp: falcon.Response) -> None:
        resp.media = self._dictionary.search_words(parse_word_query(req))


class NominalPatternsResource:
    def __init__(self, dictionary: Dictionary) -> None:
        self._dictionary = dictionary

    def on_get(self, _req: falcon.Request, resp: falcon.Response) -> None:
        resp.media = self._dictionary.nominal_patterns()
