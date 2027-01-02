import re

import pytest

from ebl.realia.infrastructure.mongo_realia_repository import MongoRealiaRepository
from ebl.realia.infrastructure.realia_search_pattern import (
    OPTIONAL_SIGNS,
    RealiaSearchPattern,
)
from ebl.tests.realia.realia_repository_helpers import insert_minimal

NAMES_WITH_SIGNS = [
    "*Rupūʾu",
    "Aʾabba",
    "Aʾaʾzi",
    "Abi-Baʾal",
    "Adad-id'ī",
    "'Ain Dara",
    "Ebabbara'",
    "“Haus” des „Gottes‘",
    "L’Aquila",
    "Nabû ʾ (Gott)",
]


def _without_signs(name: str) -> str:
    return "".join(character for character in name if character not in OPTIONAL_SIGNS)


def _matches(query: str, name: str) -> bool:
    pattern = RealiaSearchPattern.from_query(query)
    flags = re.IGNORECASE if pattern.options else 0
    return re.search(pattern.regex, name, flags) is not None


def test_optional_signs_are_the_seven_signs() -> None:
    assert sorted(OPTIONAL_SIGNS) == sorted("“”„ʾ‘’'")


@pytest.mark.parametrize("name", NAMES_WITH_SIGNS)
def test_name_is_found_by_itself(name: str) -> None:
    assert _matches(name, name)


@pytest.mark.parametrize("name", NAMES_WITH_SIGNS)
def test_name_is_found_with_its_signs_left_out(name: str) -> None:
    assert _matches(_without_signs(name), name)


@pytest.mark.parametrize("sign", OPTIONAL_SIGNS)
@pytest.mark.parametrize("template", ["{}Rupu", "Ru{}pu", "Rupu{}"])
def test_sign_is_optional_in_query_and_name(sign: str, template: str) -> None:
    with_sign = template.format(sign)

    assert _matches(with_sign, with_sign)
    assert _matches("Rupu", with_sign)
    assert _matches(with_sign, "Rupu")


@pytest.mark.parametrize("typed", OPTIONAL_SIGNS)
@pytest.mark.parametrize("stored", OPTIONAL_SIGNS)
def test_any_sign_finds_any_other(typed: str, stored: str) -> None:
    assert _matches(f"Ba{typed}al", f"Ba{stored}al")


def test_sign_does_not_stand_for_another_character() -> None:
    assert not _matches("Baʾal", "Batal")
    assert not _matches("Baal", "Ba al")


def test_letters_stay_collated() -> None:
    assert _matches("rupuu", "*Rupūʾu")
    assert _matches("HATTUSA", "Ḫattuša")


def test_regex_metacharacters_stay_literal() -> None:
    assert _matches("(a+)", "x (a+) y")
    assert not _matches("L.on", "Lion")


def test_straight_double_quotes_search_letters_as_typed() -> None:
    assert _matches('"Rupūʾu"', "*Rupūʾu")
    assert not _matches('"Rupuʾu"', "*Rupūʾu")
    assert not _matches('"rupūʾu"', "*Rupūʾu")


@pytest.mark.parametrize("query", ["Rupūʾu", "Rupūu", "rupu'u", "*Rupūʾu"])
def test_search_finds_name_with_half_ring(
    realia_repository: MongoRealiaRepository, query: str
) -> None:
    insert_minimal(realia_repository, "*Rupūʾu")
    insert_minimal(realia_repository, "Lion")

    assert [entry.id for entry in realia_repository.search(query)] == ["*Rupūʾu"]


def test_search_finds_related_term_with_apostrophe(
    realia_repository: MongoRealiaRepository,
) -> None:
    realia_repository._realia_collection.insert_one(
        {"_id": "Quelle", "relatedTerms": ["'Ain Dara"]}
    )

    for query in ["'Ain Dara", "Ain Dara"]:
        assert [entry.id for entry in realia_repository.search(query)] == ["Quelle"]


@pytest.mark.parametrize("query", ["Aʾabba", "Aabba"])
def test_name_with_sign_counts_as_whole_match(
    realia_repository: MongoRealiaRepository, query: str
) -> None:
    for identifier in ["Aabba-sulim", "Aʾabba'"]:
        insert_minimal(realia_repository, identifier)

    results = realia_repository.search(query)

    assert [entry.id for entry in results] == ["Aʾabba'", "Aabba-sulim"]
