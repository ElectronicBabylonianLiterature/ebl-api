import attr
import pytest

from ebl.common.query.parameter_parser import parse_lemma_source
from ebl.common.query.query_result import QueryItem, QueryResult
from ebl.dictionary.domain.word import WordId
from ebl.errors import DataError
from ebl.lemmatization.domain.lemmatization import LemmaProvenance, ProvenanceSource
from ebl.tests.factories.fragment import TransliteratedFragmentFactory
from ebl.transliteration.domain.line_number import LineNumber
from ebl.transliteration.domain.museum_number import MuseumNumber
from ebl.transliteration.domain.sign_tokens import Reading
from ebl.transliteration.domain.text import Text
from ebl.transliteration.domain.text_line import TextLine
from ebl.transliteration.domain.word_tokens import Word


def fragment(number: str, lemma: str, source=None):
    word = Word.of(
        [Reading.of_name("ana")],
        unique_lemma=(WordId(lemma),),
        lemma_provenance=source and LemmaProvenance(source),
    )
    return attr.evolve(
        TransliteratedFragmentFactory.build(number=MuseumNumber.of(number)),
        text=Text((TextLine(LineNumber(1), (word,)),)),
    )


MANUAL = fragment("X.1", "ana I")
MACHINE = fragment("X.2", "ana II", ProvenanceSource.MACHINE)
REVIEWED = fragment("X.3", "ana III", ProvenanceSource.MACHINE_REVIEWED)


def test_suggestions_skip_unreviewed_machine_lemmas(
    fragment_repository, lemma_repository
) -> None:
    fragment_repository.create_many([MANUAL, MACHINE, REVIEWED])

    assert sorted(lemma_repository.query_lemmas("ana", False)) == [
        ["ana I"],
        ["ana III"],
    ]


def test_collected_lemmas_skip_unreviewed_machine_lemmas(fragment_repository) -> None:
    fragment_repository.create_many([MACHINE])

    assert fragment_repository.collect_lemmas(MACHINE.number) == {}


@pytest.mark.parametrize(
    "source,expected", [("MACHINE", MACHINE), ("MACHINE_REVIEWED", REVIEWED)]
)
def test_query_by_lemma_source(fragment_repository, source, expected) -> None:
    fragment_repository.create_many([MANUAL, MACHINE, REVIEWED])

    assert fragment_repository.query({"lemmaSource": source}) == QueryResult(
        [QueryItem(expected.number, (), 0)], 0, total_documents=1
    )


@pytest.mark.parametrize("source", ["MANUAL", "machine", ""])
def test_parse_lemma_source_rejects_unknown_values(source) -> None:
    with pytest.raises(DataError):
        parse_lemma_source({"lemmaSource": source})
