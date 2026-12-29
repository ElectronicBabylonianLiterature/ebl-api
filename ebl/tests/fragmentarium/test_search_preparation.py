from ebl.fragmentarium.infrastructure.prepared_lines import PreparedLines
from ebl.tests.fragmentarium.fragment_query_preview_test_helpers import (
    COMPLEX_ATF,
    dumped_text,
)
from ebl.fragmentarium.application.fragment_query_preview import (
    matching_line_preview_of_data,
)
from ebl.transliteration.application.transliteration_query_factory import (
    TransliterationQueryFactory,
)
from ebl.transliteration.domain.atf_parsers.lark_parser import parse_atf_lark
from ebl.transliteration.domain.transliteration_query import Step


def test_prepared_lines_are_independent_of_position_and_caller():
    cache = PreparedLines()
    text = dumped_text(parse_atf_lark(COMPLEX_ATF))
    expected = matching_line_preview_of_data(text, [0])
    first = matching_line_preview_of_data(text, [0], prepare=cache)
    first["lines"][0]["content"].clear()
    assert matching_line_preview_of_data(text, [0], prepare=cache) == expected
    text["lines"].insert(0, {"type": "EmptyLine"})
    assert cache(1, text["lines"][1], None)["index"] == 1
    edited = dumped_text(parse_atf_lark("1. ma#"))
    assert matching_line_preview_of_data(
        edited, [0], prepare=cache
    ) == matching_line_preview_of_data(edited, [0])
    tiny = PreparedLines(1)
    assert matching_line_preview_of_data(
        edited, [0], prepare=tiny
    ) == matching_line_preview_of_data(edited, [0])
    assert not tiny._lines


def test_lexicon_tracks_replacements_and_ambiguity(database, sign_repository):
    fast = TransliterationQueryFactory(sign_repository, use_lexicon=True)
    reference = TransliterationQueryFactory(sign_repository)
    values = [{"value": "ma", "subIndex": 1}, {"value": "gi", "subIndex": 6}]
    database.signs.insert_one({"_id": "MA", "lists": [], "values": values})
    for query in ("ma", "gi₆", "[ma|gi₆] ?\nma * ma", "ma-ma", "ma/ma", "MA", "ma₁"):
        assert fast.create(query).lines == reference.create(query).lines
    assert fast.create("ma").readings == {"ma": Step("sign", "MA")}
    database.signs.insert_one({"_id": "BA", "lists": [], "values": values})
    assert not fast.create("ma").readings
    assert fast.create("ma").lines == reference.create("ma").lines
    database.signs.delete_one({"_id": "MA"})
    assert fast.create("ma").lines == ((Step("sign", "BA"),),)
    database.signs.delete_many({})
    assert fast.create("ma").lines == reference.create("ma").lines
