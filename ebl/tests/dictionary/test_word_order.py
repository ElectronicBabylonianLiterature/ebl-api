import pytest

from ebl.dictionary.domain.word_query import WordQuery
from ebl.dictionary.infrastructure.word_order import sort_words


def make_entry(lemma: str, *forms: str) -> dict:
    return {
        "_id": f"{lemma} I",
        "lemma": [lemma],
        "forms": [{"lemma": [form]} for form in forms],
        "guideWord": "",
        "referenceCount": 0,
    }


ENTRIES = [
    make_entry("sarrātu"),
    make_entry("sāru", "šarru"),
    make_entry("sarru"),
    make_entry("šarru"),
]


@pytest.mark.parametrize(
    "word,expected",
    [
        ("šarru", ["šarru I", "sarru I", "sāru I", "sarrātu I"]),
        ("sarru", ["sarru I", "šarru I", "sāru I", "sarrātu I"]),
    ],
)
def test_word_as_typed_comes_first(word: str, expected: list[str]) -> None:
    entries = sort_words(ENTRIES, WordQuery(word=word))
    assert [entry["_id"] for entry in entries] == expected
