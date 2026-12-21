from unittest.mock import Mock

import attr
import pytest
from bson.code import Code

from ebl.common.query.sign_positions import matching_stream
from ebl.corpus.infrastructure.chapter_query_filters import (
    filter_query_by_transliteration,
)
from ebl.corpus.infrastructure.corpus_position_index import (
    build_corpus_index,
    corpus_page,
)
from ebl.corpus.infrastructure.corpus_search_aggregations import CorpusPatternMatcher
from ebl.fragmentarium.infrastructure.canonical_signs import QUERY_COLLATION
from ebl.tests.corpus.mongo_text_repository_fixtures import CHAPTER_FILTERED_QUERY
from ebl.transliteration.application.signs_visitor import SignsVisitor
from ebl.transliteration.domain.tokens import NullSignsCollectingVisitor
from ebl.transliteration.domain.transliteration_query import Step, TransliterationQuery
from ebl.transliteration.domain.sign import Sign, SignName, Value


def _entry(key, tag="TextLine"):
    return {"manuscriptId": key, "line": {"type": tag}}


def _line(*entries):
    return {"variants": [{"manuscripts": list(entries)}]}


def _chapter(number, signs, lines):
    return {
        "textId": {"genre": "L", "category": 1, "index": number},
        "stage": "Old Babylonian",
        "name": str(number),
        "lines": lines,
        "manuscripts": [{"id": 1}, {"id": 2}],
        "signs": signs,
    }


def _page(collection, lines):
    query = {"transliteration": lines, "limit": 5}
    expected = next(
        collection.aggregate(
            CorpusPatternMatcher(query).build_pipeline(), collation=QUERY_COLLATION
        )
    )
    assert corpus_page(build_corpus_index(collection), lines, query) == expected
    return expected


def test_missing_manuscripts_preserve_variant_ordinal(database):
    database.chapters.insert_one(
        _chapter(
            1,
            ["A"],
            [{}, {"variants": [{"reconstruction": []}, {"manuscripts": [_entry(1)]}]}],
        )
    )
    page = _page(database.chapters, ((Step("sign", "A"),),))
    assert page["items"][0]["lines"] == [1]
    assert page["items"][0]["variants"] == [1]


def test_invalid_streams_do_not_abort_or_shift_search(database):
    chapters = database.chapters
    chapters.insert_many(
        [
            _chapter(1, "A", [_line(_entry(1))]),
            _chapter(2, [Code("A")], [_line(_entry(1))]),
            _chapter(3, [42, "A"], [_line(_entry(1)), _line(_entry(2))]),
            _chapter(4, {"invalid": "A"}, [_line(_entry(1))]),
        ]
    )
    pattern = ((Step("sign", "A"),),)
    assert (
        chapters.count_documents(matching_stream(pattern, manuscripts="$manuscripts"))
        == 1
    )
    page = _page(chapters, pattern)
    assert page["totalChapters"] == 1
    assert page["items"][0]["lines"] == [1]


def test_exact_type_and_manuscript_identity_under_display_collation(database):
    database.chapters.insert_many(
        [
            _chapter(1, ["A"], [_line(_entry(True))]),
            _chapter(2, ["A"], [_line(_entry(1, "Text-Line"))]),
            _chapter(3, ["A"], [_line(_entry(1))]),
        ]
    )
    page = _page(database.chapters, ((Step("sign", "A"),),))
    assert page["totalChapters"] == 1
    assert page["items"][0]["name"] == "3"


@pytest.mark.parametrize("match, source", [(0, 0), (1, 0), (2, 1)])
def test_detail_preserves_multiple_manuscript_entries_on_one_literary_line(
    match, source
):
    rows = [_line(_entry(1), _entry(1)), _line(_entry(1))]
    chapter = _chapter(1, ["A\nB\nC"], rows)
    query = Mock()
    query.match.return_value = [(match, match)]
    result = filter_query_by_transliteration(query, [chapter])[0]
    assert result["lines"] == [rows[source]]
    assert result["colophonLinesInQuery"]["colophonLinesInQuery"] == {}


def test_complete_literary_windows_only(database):
    chapters = database.chapters
    chapters.insert_many(
        [
            _chapter(1, ["A\nB"], [_line(_entry(1))]),
            _chapter(2, ["A\nB"], [_line(_entry(1)), _line(_entry(1))]),
        ]
    )
    page = _page(chapters, ((Step("sign", "A"),), (Step("sign", "B"),)))
    assert page["totalChapters"] == 1
    assert page["items"][0]["name"] == "2"
    assert page["items"][0]["lines"] == [0, 1]


def test_detail_search_counts_colophon_but_excludes_unplaced_suffix(
    text_repository, sign_repository, signs
):
    for sign in signs:
        sign_repository.create(sign)
    chapter = attr.evolve(CHAPTER_FILTERED_QUERY, signs=("MA\nKU\nABZ075",))
    text_repository.create_chapter(chapter)

    def lookup(text):
        query = TransliterationQuery(text, SignsVisitor(sign_repository))
        return text_repository.query_by_transliteration(query, 0)

    matches, total = lookup("KU")
    assert len(matches) == total == 1
    assert not matches[0].lines
    assert matches[0].colophon_lines_in_query.colophon_lines_in_query == {"1": [0]}
    assert lookup("NU") == ([], 0)
    assert lookup("KU\nNU") == ([], 0)


@pytest.mark.parametrize("last_line_is_colophon", [False, True])
@pytest.mark.parametrize("shared_line", ["TI MA", "MA TI"])
def test_detail_keeps_unique_tail_of_shared_line_matches(
    sign_repository, last_line_is_colophon: bool, shared_line: str
) -> None:
    for reading in ("ma", "ti"):
        sign_repository.create(
            Sign(SignName(reading.upper()), values=(Value(reading, 1),))
        )
    query = TransliterationQuery("ma\nti", SignsVisitor(sign_repository))
    rows = [{"number": number, **_line(_entry(1))} for number in range(3)]
    stream = f"MA\n{shared_line}\nTI"
    literary = rows[:2] if last_line_is_colophon else rows
    chapter = _chapter(1, [stream], literary)
    if last_line_is_colophon:
        chapter["manuscripts"][0]["colophon"] = {"lines": [{"type": "TextLine"}]}
    result = filter_query_by_transliteration(query, [chapter])[0]
    assert result["lines"] == literary
    expected = {"1": [0]} if last_line_is_colophon else {}
    assert result["colophonLinesInQuery"]["colophonLinesInQuery"] == expected


def test_detail_search_rejects_phantom_colophon_rows(database):
    query = TransliterationQuery("?\n?", NullSignsCollectingVisitor())
    chapter = _chapter(1, ["A\nA\nA"], [{}, _line(_entry(True)), _line(_entry(1))])
    criteria = matching_stream(query.lines, manuscripts="$manuscripts")
    database.chapters.insert_one(chapter)
    assert database.chapters.count_documents(criteria) == 0
    assert not filter_query_by_transliteration(query, [chapter])[0]["lines"]


def test_detail_search_keeps_only_the_mapped_overlap(database):
    query = TransliterationQuery("?\n?", NullSignsCollectingVisitor())
    chapter = _chapter(1, ["A\nA\nA"], [_line(_entry(1))])
    chapter["manuscripts"][0]["colophon"] = {"lines": [{"type": "TextLine"}]}
    database.chapters.insert_one(chapter)
    criteria = matching_stream(query.lines, manuscripts="$manuscripts")
    assert database.chapters.count_documents(criteria) == 1
    [detail] = filter_query_by_transliteration(query, [chapter])
    assert len(detail["lines"]) == 1
    assert detail["colophonLinesInQuery"]["colophonLinesInQuery"] == {"1": [0]}


def test_chapter_cannot_complete_a_match_with_an_unplaced_line():
    chapter = attr.evolve(
        CHAPTER_FILTERED_QUERY, signs=("A\nB\nC\nD",), is_filtered_query=False
    )
    query = TransliterationQuery("?\n?\n?", NullSignsCollectingVisitor())
    assert not chapter.get_matching_lines(query)
    assert not chapter.get_matching_colophon_lines(query)
