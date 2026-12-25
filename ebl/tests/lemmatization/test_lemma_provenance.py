import attr
import pytest

from ebl.dictionary.domain.word import WordId
from ebl.lemmatization.domain.lemmatization import (
    LemmaProvenance,
    LemmatizationToken,
    ProvenanceSource,
    resolve_provenance,
)
from ebl.transliteration.application.lemmatization_schema import (
    LemmatizationTokenSchema,
)
from ebl.transliteration.application.storage_serialization import (
    storage_serialization,
)
from ebl.transliteration.application.token_schemas import OneOfTokenSchema
from ebl.transliteration.domain.sign_tokens import Reading
from ebl.transliteration.domain.word_tokens import Word

LEMMA = (WordId("a I"),)
OTHER_LEMMA = (WordId("b I"),)
MACHINE = LemmaProvenance(ProvenanceSource.MACHINE, "pipeline-0.1", 0.9)
REVIEWED = LemmaProvenance(ProvenanceSource.MACHINE_REVIEWED)


def word(lemma=(), provenance=None) -> Word:
    return Word.of(
        [Reading.of_name("bu")], unique_lemma=lemma, lemma_provenance=provenance
    )


@pytest.mark.parametrize(
    "old,old_provenance,new,requested,expected",
    [
        ((), None, LEMMA, None, None),
        ((), None, LEMMA, MACHINE, MACHINE),
        (LEMMA, MACHINE, LEMMA, None, MACHINE),
        (LEMMA, None, LEMMA, None, None),
        (LEMMA, MACHINE, OTHER_LEMMA, None, None),
        (LEMMA, MACHINE, OTHER_LEMMA, REVIEWED, REVIEWED),
        (
            LEMMA,
            MACHINE,
            LEMMA,
            REVIEWED,
            attr.evolve(REVIEWED, run="pipeline-0.1"),
        ),
        (LEMMA, MACHINE, (), None, None),
    ],
)
def test_resolve_provenance(old, old_provenance, new, requested, expected) -> None:
    assert resolve_provenance(old, old_provenance, new, requested) == expected


def test_set_and_annotate_lemma() -> None:
    machine = word().set_unique_lemma(LemmatizationToken("bu", LEMMA, MACHINE))

    assert machine.lemma_provenance == MACHINE
    assert machine.annotate_lemma(LEMMA).lemma_provenance == attr.evolve(
        MACHINE, source=ProvenanceSource.MACHINE_REVIEWED
    )
    assert machine.annotate_lemma(OTHER_LEMMA).lemma_provenance is None


@pytest.mark.parametrize("provenance", [None, MACHINE])
def test_merge_keeps_provenance(provenance) -> None:
    old = word(LEMMA, provenance)

    assert old.merge(word()) == old


@pytest.mark.parametrize("provenance", [None, MACHINE])
def test_serialization(provenance) -> None:
    token = word(LEMMA, provenance)
    dumped = OneOfTokenSchema().dump(token)

    assert ("lemmaProvenance" in dumped) is (provenance is not None)
    assert OneOfTokenSchema().load(dumped) == token


def test_missing_provenance_is_not_stored() -> None:
    with storage_serialization():
        assert "lemmaProvenance" not in OneOfTokenSchema().dump(word())


def test_load_lemmatization_token() -> None:
    assert LemmatizationTokenSchema().load(
        {
            "value": "bu",
            "uniqueLemma": ["a I"],
            "lemmaProvenance": {"source": "MACHINE_REVIEWED"},
        }
    ) == LemmatizationToken("bu", LEMMA, attr.evolve(REVIEWED))
