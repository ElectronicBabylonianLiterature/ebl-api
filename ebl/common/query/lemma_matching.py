"""Lemma conditions for queries that run with a collation that ignores punctuation.

Such a collation treats the lemma of an ending ("-u I") and the word spelled alike
("u I") as equal. A search for the word finds both; a search for the ending must
find only the ending. Regular expressions are not subject to the collation.
"""

import re
from typing import Dict, List, Sequence, Union

from bson.regex import Regex

ENDING_MARKER = "-"
LemmaTerm = Union[str, Regex]


def _is_ending(lemma: str) -> bool:
    return lemma.startswith(ENDING_MARKER)


def _exact_pattern(lemma: str) -> str:
    return f"^{re.escape(lemma)}$"


def _terms(lemma: str) -> List[LemmaTerm]:
    # The plain string keeps the query on the collated index.
    terms: List[LemmaTerm] = [lemma]
    if _is_ending(lemma):
        terms.append(Regex(_exact_pattern(lemma)))
    return terms


def has_lemma(path: str, lemma: str) -> Dict:
    return {path: {"$all": _terms(lemma)} if _is_ending(lemma) else lemma}


def has_all_lemmas(path: str, lemmas: Sequence[str]) -> Dict:
    return {path: {"$all": [term for lemma in lemmas for term in _terms(lemma)]}}


def has_any_lemma(path: str, lemmas: Sequence[str]) -> Dict:
    if any(_is_ending(lemma) for lemma in lemmas):
        return {"$or": [has_lemma(path, lemma) for lemma in lemmas]}
    return {path: {"$in": lemmas}}


def lemma_in_array(lemma: str, array: Union[str, Dict]) -> Dict:
    if not _is_ending(lemma):
        return {"$in": [{"$literal": lemma}, array]}
    return {
        "$anyElementTrue": [
            {
                "$map": {
                    "input": array,
                    "as": "lemma",
                    "in": {
                        "$regexMatch": {
                            "input": "$$lemma",
                            "regex": {"$literal": _exact_pattern(lemma)},
                        }
                    },
                }
            }
        ]
    }
