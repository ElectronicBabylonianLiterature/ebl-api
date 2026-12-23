from unittest.mock import patch

from bson import BSON

from ebl.fragmentarium.application.fragment_query_preview import preview_line_of
from ebl.fragmentarium.infrastructure.prepared_lines import PreparedLines
from ebl.tests.fragmentarium.fragment_query_preview_test_helpers import (
    dumped_text,
    numbered_atf,
)
from ebl.transliteration.application.line_schemas import TextLineSchema
from ebl.transliteration.domain.atf_parsers.lark_parser import parse_atf_lark


def test_prepared_lines_evicts_the_least_recently_used_preview() -> None:
    text = dumped_text(parse_atf_lark(numbered_atf(3, word="ma")))
    first, second, third = text["lines"]
    preview = preview_line_of(0, first)
    del preview["index"]
    cache = PreparedLines(budget=2 * len(BSON.encode(preview)))
    schema = TextLineSchema()

    with patch.object(schema, "load", wraps=schema.load) as load:
        cache(0, first, schema)
        cache(1, second, schema)
        refreshed = cache(2, first, schema)
        assert refreshed == {**preview, "index": 2}
        assert load.call_count == 2

        inserted = cache(3, third, schema)
        retained = cache(4, first, schema)
        repeated = cache(5, third, schema)
        assert inserted == preview_line_of(3, third)
        assert retained == {**preview, "index": 4}
        assert repeated == {**inserted, "index": 5}
        assert load.call_count == 3

        reloaded = cache(6, second, schema)
        assert reloaded == preview_line_of(6, second)
        assert load.call_count == 4
