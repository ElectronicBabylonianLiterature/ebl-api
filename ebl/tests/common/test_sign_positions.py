"""Cross-check MongoDB with independent token and window expectations."""

from itertools import product
from typing import cast
from unittest.mock import Mock

import pytest
from pymongo.errors import WriteError

from ebl.common.query.sign_positions import matching_starts, matching_stream
from ebl.corpus.infrastructure.chapter_query_filters import find_manuscript_matches
from ebl.corpus.infrastructure.corpus_search_aggregations import CorpusPatternMatcher
from ebl.fragmentarium.infrastructure.canonical_signs import (
    CODES,
    FIELD,
    INDEX,
    QUERY_COLLATION,
    candidate_stages,
    canonical_fields,
    stored_with_signs,
    write_validator,
)
from ebl.fragmentarium.infrastructure.fragment_pattern_matcher import PatternMatcher
from ebl.io.fragments.canonical_index import set_guard
from ebl.provenance.application.provenance_lookup import ProvenanceLookup
from ebl.transliteration.domain.transliteration_query import (
    Step,
    literal_line,
    matches_line,
)


PROVENANCE_LOOKUP = cast(ProvenanceLookup, Mock(spec=ProvenanceLookup))
A, B = Step("sign", "ABZ366"), Step("sign", "ABZ543")
ANY, PLUS = Step("any"), Step("plus")
CHOICE = (Step("begin"), A, Step("or"), B, Step("end"))


def test_sign_language_agrees_with_independent_positions(database):
    tokens = [
        "ABZ366",
        "ABZ543",
        "ABZ366/ABZ13",
        "ABZ13/ABZ366",
        "ABZ366/ABZ543",
        "ABZ3660",
        "ABZ0366",
        "ABZ366a",
        "X",
    ]
    lines = [
        " ".join(row) for size in range(1, 4) for row in product(tokens, repeat=size)
    ]
    lines += ["", "ABZ366 X X ABZ543", "ABZ366 ABZ543 X ABZ366", "ABZ366/ABZ366"]
    database.inputs.insert_many(
        [{"_id": i, "signs": line} for i, line in enumerate(lines)]
    )
    cases = [
        ((A,), lambda a, b, n: bool(a)),
        ((A, B), lambda a, b, n: any(i + 1 in b for i in a)),
        ((Step("sign", "ABZ366/ABZ543"),), lambda a, b, n: False),
        (
            (Step("begin"), Step("sign", "ABZ366/ABZ543"), Step("or"), A, Step("end")),
            lambda a, b, n: bool(a),
        ),
        ((A, ANY, B), lambda a, b, n: any(i + 2 in b for i in a)),
        ((A, PLUS, B), lambda a, b, n: any(j > i + 1 for i in a for j in b)),
        ((PLUS, A), lambda a, b, n: any(i > 0 for i in a)),
        ((B, PLUS), lambda a, b, n: any(i < n - 1 for i in b)),
        ((*CHOICE, ANY, A), lambda a, b, n: any(i + 2 in a for i in a | b)),
        (
            (A, *CHOICE, *CHOICE),
            lambda a, b, n: any(i + 1 in a | b and i + 2 in a | b for i in a),
        ),
        (
            (Step("begin"), A, B, Step("or"), B, Step("end"), A),
            lambda a, b, n: any(i + 1 in a for i in b),
        ),
    ]
    projections = {
        f"p{i}": matching_starts([line], "$signs") for i, (line, _) in enumerate(cases)
    }
    rows = database.inputs.aggregate(
        [{"$project": projections}], collation=QUERY_COLLATION
    )
    count = 0
    for row in rows:
        count += 1
        line = lines[row["_id"]]
        positions = [set(pos.split("/")) for pos in line.split()]
        a = {i for i, readings in enumerate(positions) if A.text in readings}
        b = {i for i, readings in enumerate(positions) if B.text in readings}
        for i, (steps, check) in enumerate(cases):
            expected = check(a, b, len(positions))
            assert matches_line(steps, line) == expected, (steps, line)
            assert row[f"p{i}"] == ([0] if expected else []), (steps, line)
    assert count == len(lines)


def test_adjacent_windows_stay_inside_one_manuscript(database):
    database.chapters.insert_many(
        [
            {"_id": 1, "signs": ["ABZ366", "ABZ543"]},
            {"_id": 2, "signs": ["ABZ366/ABZ13\nABZ543"]},
            {"_id": 3, "signs": ["ABZ366\n\nABZ543"]},
            {"_id": 4, "signs": [None, "ABZ366 ABZ543"]},
        ]
    )
    criteria = matching_stream([(A,), (B,)])
    assert [row["_id"] for row in database.chapters.find(criteria)] == [2]


def test_indexed_line_postings_equal_direct_matching_and_follow_edits(database):
    coll = database.fragments
    source = [
        "ABZ366 ABZ366\nABZ13/ABZ366\nABZ543",
        "ABZ0366",
        "ABZ3660",
        "ABZ366a",
        "ABZ366/ABZ13 ABZ543",
        "ABZ366 ABZ543",
        "ABZ543\nABZ366",
        "X|ABZ366",
        "ABZ366",
    ]
    for i, stream in enumerate(source):
        coll.insert_one(
            stored_with_signs(
                {
                    "_id": str(i),
                    "museumNumber": {"number": str(i)},
                    "_sortKey": i,
                    "signs": stream,
                    "authorizedScopes": ["private"] if i == 8 else [],
                    "text": {
                        "lines": [{"type": "Surface"}]
                        + [{"type": "TextLine"} for _ in stream.split("\n")]
                    },
                }
            )
        )
    coll.create_index(CODES, name=INDEX, collation=QUERY_COLLATION)
    set_guard(coll, ready=False)
    set_guard(coll, ready=True)

    def result(patterns, indexed):
        query = {"transliteration": patterns, "limit": 51}
        candidates = candidate_stages(coll, patterns) if indexed else []
        pipeline = (
            candidates
            + PatternMatcher(
                query, PROVENANCE_LOOKUP, indexed=bool(candidates)
            ).build_pipeline()
        )
        return next(coll.aggregate(pipeline, collation=QUERY_COLLATION))

    for pattern in [
        [(A,)],
        [(A, B)],
        [(A,), (B,)],
        [CHOICE],
        [(A, *CHOICE)],
        [(ANY, PLUS)],
    ]:
        assert result(pattern, True) == result(pattern, False)
    exact = result([(A,)], True)
    assert (exact["totalDocuments"], exact["matchCountTotal"]) == (5, 6)
    assert exact["items"][0]["matchingLines"] == [1, 2]
    assert [row["_id"] for row in result([(A, B)], True)["items"]] == ["4", "5"]
    with pytest.raises(WriteError):
        coll.update_one({"_id": "0"}, {"$set": {FIELD + ".lineNumbers": []}})
    coll.update_one(
        {"_id": "0"}, {"$set": {"signs": "ABZ543", **canonical_fields("ABZ543")}}
    )
    assert result([(A,)], True)["totalDocuments"] == 4


def test_transliteration_pipelines_have_no_expression_matching_operators():
    for pattern in [[(A,)], [(A, PLUS, B)], [(*CHOICE, ANY), literal_line("X")]]:
        query = {"transliteration": pattern, "limit": 5}
        for operation in (
            PatternMatcher(query, PROVENANCE_LOOKUP).build_pipeline(),
            PatternMatcher(query, PROVENANCE_LOOKUP, indexed=True).build_pipeline(),
            CorpusPatternMatcher(query).build_pipeline(),
            matching_stream(pattern),
            write_validator(True),
        ):
            assert "$regex" not in repr(operation)
            assert "$function" not in repr(operation)


def test_null_manuscript_does_not_shift_the_matching_manuscript():
    query = Mock()
    query.match.return_value = [(0, 0)]
    matches = find_manuscript_matches(
        query,
        {
            "signs": [None, "KU"],
            "manuscripts": [
                {"id": 13},
                {"id": 42, "colophon": {"lines": [{"type": "TextLine"}]}},
            ],
            "lines": [],
        },
    )
    query.match.assert_called_once_with("KU", line_count=1)
    assert matches == [(42, {(0, 0): None}, [])]


def test_malformed_stream_cannot_abort_a_scan_of_valid_fragments(database):
    collection = database.fragments
    collection.insert_many(
        [
            {
                "_id": str(i),
                "signs": stream,
                "text": {"lines": [{"type": "TextLine"}]},
            }
            for i, stream in enumerate([None, 42, ["ABZ366"], {}, "ABZ366"])
        ]
    )
    for pattern in [(A,), (ANY,), CHOICE]:
        query = {"transliteration": [pattern], "limit": 1}
        pipeline = PatternMatcher(query, PROVENANCE_LOOKUP).build_pipeline()
        result = next(collection.aggregate(pipeline, collation=QUERY_COLLATION))
        assert result["totalDocuments"] == 1
        assert result["items"][0]["_id"] == "4"


def test_wildcard_width_matches_positions_without_a_program(database) -> None:
    database.inputs.insert_many(
        [
            {"_id": index, "signs": line}
            for index, line in enumerate(["A/B", "A  B", "A/B X C"])
        ]
    )
    starts = matching_starts([(ANY, PLUS)], "$signs")
    assert "$reduce" not in repr(starts)
    assert [
        row["start"]
        for row in database.inputs.aggregate(
            [{"$sort": {"_id": 1}}, {"$project": {"start": starts}}]
        )
    ] == [[], [0], [0]]
