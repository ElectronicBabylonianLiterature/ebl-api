from random import Random
from unittest.mock import Mock

import pytest

from ebl.common.query.position_index import PositionIndex, indexed_pattern
from ebl.common.query.search_snapshot import SearchSnapshot
from ebl.corpus.infrastructure.corpus_position_index import (
    build_corpus_index,
    corpus_page,
)
from ebl.corpus.infrastructure.corpus_search_aggregations import CorpusPatternMatcher
from ebl.fragmentarium.infrastructure.canonical_signs import QUERY_COLLATION
from ebl.fragmentarium.infrastructure.fragment_pattern_matcher import PatternMatcher
from ebl.fragmentarium.infrastructure.fragment_position_index import (
    build_fragment_index,
    fragment_page,
)
from ebl.transliteration.domain.transliteration_query import Step, matches_line


A = Step("sign", "A")
B = Step("sign", "B")
ANY = Step("any")
PLUS = Step("plus")
CHOICE = (Step("begin"), A, B, Step("or"), B, Step("end"))


def test_only_mapped_positions_can_complete_a_window():
    index = PositionIndex()
    index.add_stream(0, "A\nA\nA", [1])
    index.add_stream(1, "A\nA\nA", [1, 3])
    assert index.starts(((A,), (A,))) == {1: [1]}


def test_generated_windows_match_reference():
    random = Random(871)
    tokens = ["A", "B", "A/B", "B/A", "C|A", "C|A/B", "AB", "A0", "?", "X", ""]
    atoms = [
        (A,),
        (B,),
        (ANY,),
        (PLUS,),
        CHOICE,
        (Step("begin"), PLUS, Step("or"), ANY, B, Step("end")),
    ]
    for _ in range(10_000):
        lines = [
            tuple(
                step
                for _ in range(random.randint(1, 4))
                for step in random.choice(atoms)
            )
            for _ in range(random.randint(1, 3))
        ]
        rows = [
            " ".join(random.choices(tokens, k=random.randint(0, 9))) for _ in range(5)
        ]
        index = PositionIndex()
        index.add_stream(0, "\n".join(rows), range(len(rows)))
        expected = [
            i
            for i in range(len(rows) - len(lines) + 1)
            if all(matches_line(p, rows[i + n]) for n, p in enumerate(lines))
        ]
        assert index.starts(lines).get(0, []) == expected, (lines, rows)


@pytest.mark.parametrize(
    "other",
    [
        {"lemmas": ["ina I"]},
        {"count": "page"},
        {"project": "CAIC"},
        {"futureFilter": True},
        {"transliteration": ["A/B"]},
        {"transliteration": ["C|A"]},
    ],
)
def test_unhandled_shapes_use_pipeline(other):
    assert not indexed_pattern({"limit": 1, "transliteration": ["A"], **other})


def test_exact_pages_and_manuscript_boundaries(database):
    for n, signs in enumerate(["A\nA\nA", "A\nB", "B\nA", "A/B", "A"]):
        database.fragments.insert_one(
            {
                "_id": f"K.{n}",
                "museumNumber": {"number": str(n)},
                "_sortKey": n,
                "authorizedScopes": ["private"] if n == 4 else [],
                "signs": signs,
                "text": {
                    "lines": [{"type": "Surface"}]
                    + [{"type": "TextLine"} for _ in signs.split("\n")]
                },
            }
        )
        database.chapters.insert_one(
            {
                "textId": {"genre": "L", "category": 1, "index": n + 1},
                "stage": "Old Babylonian",
                "name": str(n),
                "manuscripts": [{"id": 1}, {"id": 2}],
                "signs": [signs, "B\nA"],
                "lines": [
                    {
                        "variants": [
                            {
                                "manuscripts": [
                                    {"manuscriptId": k, "line": {"type": "TextLine"}}
                                    for k in (1, 2)
                                ]
                            }
                        ]
                    }
                    for _ in range(3)
                ],
            }
        )
    fragments = build_fragment_index(database.fragments)
    corpus = build_corpus_index(database.chapters)
    for pattern in [
        ((A,),),
        ((A,), (A,)),
        ((A,), (B,)),
        (CHOICE,),
        ((PLUS,),),
        ((ANY,),),
        ((A, B),),
    ]:
        for offset in (0, 2, 8):
            query = {"transliteration": pattern, "offset": offset, "limit": 2}
            for source, matcher, actual in (
                (
                    database.fragments,
                    PatternMatcher(query, Mock()),
                    fragment_page(fragments, pattern, query),
                ),
                (
                    database.chapters,
                    CorpusPatternMatcher(query),
                    corpus_page(corpus, pattern, query),
                ),
            ):
                expected = next(
                    source.aggregate(
                        matcher.build_pipeline(), collation=QUERY_COLLATION
                    )
                )
                assert actual == expected


def test_majority_check_waits_for_observed_write_only(monkeypatch):
    from pymongo import ReadPreference

    source = Mock(read_preference=ReadPreference.PRIMARY)
    snapshot = SearchSnapshot(source, build_fragment_index)

    def hello(latest, committed, election=1):
        return {
            "isWritablePrimary": True,
            "setName": "replica",
            "topologyVersion": {"processId": "server"},
            "electionId": election,
            "lastWrite": {
                "opTime": {"ts": latest},
                "majorityOpTime": {"ts": committed},
            },
        }

    clock = Mock(return_value=0)
    monkeypatch.setattr("ebl.common.query.search_snapshot.monotonic", clock)
    monkeypatch.setattr("ebl.common.query.search_snapshot.sleep", Mock())
    source.database.command.side_effect = [hello(20, 19), hello(21, 20)]
    assert snapshot._primary() == ("server", 1)
    source.database.command.side_effect = [hello(20, 19), hello(21, 20, election=2)]
    assert snapshot._primary() is None
    clock.side_effect = [0, 0.1]
    source.database.command.side_effect = [hello(20, 19)]
    assert snapshot._primary() is None


def test_snapshot_invalidates_on_external_change(replica, monkeypatch):
    source = replica.fragments
    source.insert_one(
        {"_id": "X.1", "signs": "A", "text": {"lines": [{"type": "TextLine"}]}}
    )
    snapshot = SearchSnapshot(source, build_fragment_index)
    monkeypatch.setattr("ebl.common.query.search_snapshot.Thread", Mock())
    for change in (
        lambda: source.update_one({}, {"$set": {"authorizedScopes": ["private"]}}),
        lambda: source.replace_one({}, {"signs": "B"}),
        lambda: source.delete_many({}),
        lambda: source.insert_one({"_id": "X.2", "signs": "A"}),
    ):
        snapshot._warm()
        assert snapshot.current() is not None
        change()
        assert snapshot.current() is None
        assert snapshot._index is None
