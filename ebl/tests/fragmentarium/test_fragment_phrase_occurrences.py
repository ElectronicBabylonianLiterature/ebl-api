from typing import cast

import attr
import pytest

from ebl.common.query.query_result import LemmaQueryType
from ebl.dictionary.domain.word import WordId
from ebl.fragmentarium.application.fragment_query_summary_schema import (
    FragmentQuerySummarySchema,
)
from ebl.fragmentarium.infrastructure.fragment_lemma_matcher import EmptyMatcher
from ebl.fragmentarium.infrastructure.mongo_fragment_repository import (
    MongoFragmentRepository,
)
from ebl.tests.factories.fragment import LemmatizedFragmentFactory
from ebl.transliteration.domain.line_number import LineNumber
from ebl.transliteration.domain.sign_tokens import Reading
from ebl.transliteration.domain.text_line import TextLine
from ebl.transliteration.domain.word_tokens import Word


def test_absent_filter_contributes_no_match_stages() -> None:
    matcher = EmptyMatcher()
    assert not matcher
    assert matcher.build_pipeline() == []


@pytest.mark.parametrize("with_sign,expected_count", [(False, 2), (True, 1)])
def test_overlapping_phrase_counts_and_distinct_preview(
    fragment_repository: MongoFragmentRepository, with_sign: bool, expected_count: int
) -> None:
    fragment = LemmatizedFragmentFactory.build()
    word = Word.of(
        [Reading.of_name("ku")], unique_lemma=(WordId("ku I"), WordId("ku II"))
    )
    line = TextLine.of_iterable(LineNumber(1), [word, word, word])
    fragment_repository.create(
        attr.evolve(
            fragment, signs="KU KU KU", text=attr.evolve(fragment.text, lines=[line])
        )
    )
    result = fragment_repository.query(
        {
            "lemmas": ["ku I", "ku I"],
            "lemmaOperator": LemmaQueryType.PHRASE,
            "limit": 1,
            **({"transliteration": ["KU"]} if with_sign else {}),
        }
    )
    item = result.items[0]
    assert result.match_count_total == item.match_count == expected_count
    preview = cast(dict, FragmentQuerySummarySchema().dump(item))["matchingLinePreview"]
    assert [line["index"] for line in preview["lines"]] == [0]
    assert preview["totalMatchingLines"] == 1
