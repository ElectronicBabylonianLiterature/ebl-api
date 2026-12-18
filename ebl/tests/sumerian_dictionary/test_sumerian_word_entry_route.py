import falcon

from ebl.sumerian_dictionary.domain.sumerian_word import (
    AkkadianEquivalent,
    Attestation,
    AttestationPeriod,
)
from ebl.tests.factories.sumerian_dictionary import (
    SumerianWordFactory,
    build_complete_word,
)
from ebl.tests.factories.sumerian_dictionary_entry import meanings
from ebl.tests.sumerian_dictionary.conftest import InsertWords

STORED_EQUIVALENTS = ("danānu II", "aqāru I", "danānu I")
STORED_PERIODS = ("Uncertain", "Ur III", "Early Dynastic")


def test_entry_route_serves_equivalents_and_periods_as_stored(
    reader_client, insert_words: InsertWords
) -> None:
    word = SumerianWordFactory.build(
        akkadian_equivalents=tuple(
            AkkadianEquivalent(word_id, "borger") for word_id in STORED_EQUIVALENTS
        ),
        attestation=Attestation(
            3,
            tuple(AttestationPeriod(name, (name,), True) for name in STORED_PERIODS),
        ),
    )
    insert_words(word)

    result = reader_client.simulate_get(f"/sumerian-words/{word.id}")

    assert result.status == falcon.HTTP_OK
    assert [
        equivalent["wordId"] for equivalent in result.json["akkadianEquivalents"]
    ] == list(STORED_EQUIVALENTS)
    assert [period["name"] for period in result.json["attestation"]["periods"]] == list(
        STORED_PERIODS
    )


def test_entry_route_keeps_compound_trees_after_link_resolution(
    reader_client, insert_words: InsertWords
) -> None:
    word = build_complete_word()
    insert_words(
        word,
        SumerianWordFactory.build(id="o0000002", homonym="II", guide_word="my king"),
    )

    result = reader_client.simulate_get(f"/sumerian-words/{word.id}")

    compound = result.json["compounds"][0]
    assert compound["homonym"] == "II"
    assert compound["guideWord"] == "my king"
    assert compound["rendering"]["parts"][1] == {"text": " … ", "cuneiform": []}
    assert len(compound["meanings"]) == len(meanings())
    assert compound["meanings"][0]["groups"][0]["senses"][1]["gloss"] == "déborder"
