import falcon
import pytest

from ebl.common.domain.period import Period
from ebl.fragmentarium.domain.fragment import Script
from ebl.tests.factories.fragment import (
    LemmatizedFragmentFactory,
    TransliteratedFragmentFactory,
)
from ebl.tests.fragmentarium.fragment_query_test_helpers import (
    query_item_of,
    query_result_of,
    query_summary_of,
)
from ebl.transliteration.domain.line_number import LineNumber
from ebl.transliteration.domain.museum_number import MuseumNumber
from ebl.transliteration.domain.sign import Sign, SignListRecord, SignName, Value
from ebl.transliteration.domain.atf_parsers.lark_parser import parse_atf_lark
from ebl.io.fragments.canonical_index import set_guard
from ebl.fragmentarium.infrastructure.canonical_signs import (
    CODES,
    INDEX,
    QUERY_COLLATION,
)
from ebl.transliteration.domain.sign_tokens import Reading
from ebl.transliteration.domain.text import Text
from ebl.transliteration.domain.text_line import TextLine
from ebl.transliteration.domain.word_tokens import Word


def test_query_fragmentarium_transliteration(
    client, fragmentarium, sign_repository, signs
):
    transliterated_fragments = [
        TransliteratedFragmentFactory.build(
            number=MuseumNumber.of("X.123"), script=Script(Period.MIDDLE_ASSYRIAN)
        ),
        TransliteratedFragmentFactory.build(
            number=MuseumNumber.of("X.5"), script=Script(Period.LATE_BABYLONIAN)
        ),
        TransliteratedFragmentFactory.build(
            number=MuseumNumber.of("X.42"), script=Script(Period.LATE_BABYLONIAN)
        ),
    ]
    for index, fragment in enumerate(transliterated_fragments):
        fragmentarium.create(fragment, sort_key=index)
    for sign in signs:
        sign_repository.create(sign)

    result = client.simulate_get(
        "/fragments/query",
        params={"transliteration": "ma-tu₂"},
    )

    assert result.status == falcon.HTTP_OK
    assert result.json == query_result_of(
        [
            query_item_of(fragment, matching_lines=[3])
            for fragment in transliterated_fragments
        ],
        3,
        total_documents=3,
    )
    assert "matchingLinePreview" not in result.json["items"][0]
    assert "hasPhoto" not in result.json["items"][0]
    assert "thumbnailPath" not in result.json["items"][0]
    assert "text" not in result.json["items"][0]
    assert "record" not in result.json["items"][0]
    assert "atf" not in result.json["items"][0]


def test_query_fragmentarium_transliteration_limit_preserves_total_count(
    client, fragmentarium, sign_repository, signs
):
    transliterated_fragments = [
        TransliteratedFragmentFactory.build(
            number=MuseumNumber.of(f"X.{index}"),
            script=Script(Period.LATE_BABYLONIAN),
        )
        for index in range(5)
    ]
    for fragment in transliterated_fragments:
        fragmentarium.create(fragment)
    for sign in signs:
        sign_repository.create(sign)

    result = client.simulate_get(
        "/fragments/query",
        params={"transliteration": "ma-tu₂", "limit": "2"},
    )

    assert result.status == falcon.HTTP_OK
    assert len(result.json["items"]) == 2
    assert result.json["matchCountTotal"] == 5
    assert result.json["isMatchCountTotalExact"] is True
    assert result.json["hasNextPage"] is None


def test_query_fragmentarium_transliteration_count_exact(
    client, fragmentarium, sign_repository, signs
):
    transliterated_fragments = [
        TransliteratedFragmentFactory.build(
            number=MuseumNumber.of(f"X.{index}"),
            script=Script(Period.LATE_BABYLONIAN),
        )
        for index in range(3)
    ]
    for fragment in transliterated_fragments:
        fragmentarium.create(fragment)
    for sign in signs:
        sign_repository.create(sign)

    result = client.simulate_get(
        "/fragments/query",
        params={"transliteration": "ma-tu₂", "limit": "2", "count": "exact"},
    )

    assert result.status == falcon.HTTP_OK
    assert result.json["matchCountTotal"] == 3
    assert result.json["isMatchCountTotalExact"] is True
    assert result.json["hasNextPage"] is None


def test_query_fragmentarium_kur2_transliteration_returns_summary(
    client, fragmentarium, sign_repository
):
    fragment = TransliteratedFragmentFactory.build(
        number=MuseumNumber.of("X.4936"),
        signs="KUR₂",
        text=Text(
            (
                TextLine.of_iterable(
                    LineNumber(1), (Word.of([Reading.of_name("kur", 2)]),)
                ),
            )
        ),
    )
    fragmentarium.create(fragment)
    sign_repository.create(Sign(SignName("KUR₂"), values=(Value("kur", 2),)))

    result = client.simulate_get(
        "/fragments/query",
        params={"transliteration": "kur₂", "limit": "1"},
    )

    assert result.status == falcon.HTTP_OK
    assert result.json == query_result_of(
        [query_summary_of(fragment, matching_lines=[0])],
        1,
        bibliography_documents={},
        total_documents=1,
    )
    assert result.json["items"][0]["matchingLinePreview"]["parserVersion"] is not None
    assert "description" in result.json["items"][0]
    assert "script" in result.json["items"][0]
    assert "hasPhoto" in result.json["items"][0]
    preview_line = result.json["items"][0]["matchingLinePreview"]["lines"][0]
    assert preview_line["type"] == "TextLine"
    assert preview_line["content"][0]["value"] == "kur₂"
    assert preview_line["content"][0]["cleanValue"] == "kur₂"
    assert preview_line["content"][0]["type"] == "Word"
    assert preview_line["content"][0]["parts"]


@pytest.mark.parametrize(
    "lemma_operator,lemmas,expected_lines",
    [
        ("and", "ana I+ginâ I", [1]),
        ("or", "ginâ I+bamātu I+mu I", [1, 2, 3]),
        ("line", "u I+kīdu I", [2]),
        ("phrase", "mu I+tamalāku I", [3]),
    ],
)
def test_query_fragmentarium_lemmas(
    client, fragmentarium, lemma_operator, lemmas, expected_lines
):
    fragment = LemmatizedFragmentFactory.build()
    fragmentarium.create(fragment)

    result = client.simulate_get(
        "/fragments/query",
        params={"lemmaOperator": lemma_operator, "lemmas": lemmas},
    )

    assert result.status == falcon.HTTP_OK
    assert result.json == query_result_of(
        [query_item_of(fragment, matching_lines=expected_lines)],
        len(expected_lines),
        total_documents=1,
    )


def test_kur_and_variant_sequences_with_and_without_line_index(
    client, fragmentarium, sign_repository, database
):
    for reading, code in (("kur", "366"), ("ma", "13")):
        sign_repository.create(
            Sign(
                SignName(reading.upper()),
                lists=(SignListRecord("ABZ", code),),
                values=(Value(reading, 1),),
            )
        )
    fragment = TransliteratedFragmentFactory.build(
        number=MuseumNumber.of("X.366"),
        authorized_scopes=(),
        text=parse_atf_lark("@obverse\n1. kur/ma ma\n2. kur kur ma\n@reverse\n3. ma"),
        signs="ABZ366/ABZ13 ABZ13\nABZ366 ABZ366 ABZ13\nABZ13",
    )
    fragmentarium.create(fragment)
    cases = {
        "kur": ([1, 2], 2),
        "kur ma": ([1, 2], 2),
        "kur ? ma": ([2], 1),
        "kur * ma": ([2], 1),
        "[kur|ma] ma": ([1, 2], 2),
        "kur\nma": ([1, 2, 2, 4], 2),
    }

    def check_results():
        for query, (lines, count) in cases.items():
            response = client.simulate_get(
                "/fragments/query", params={"transliteration": query}
            )
            assert response.status == falcon.HTTP_OK, (query, response.json)
            assert response.json == query_result_of(
                [query_item_of(fragment, matching_lines=lines, match_count=count)],
                count,
                total_documents=1,
            ), query

    check_results()
    collection = database.fragments
    collection.create_index(CODES, name=INDEX, collation=QUERY_COLLATION)
    set_guard(collection, ready=False)
    set_guard(collection, ready=True)
    check_results()
