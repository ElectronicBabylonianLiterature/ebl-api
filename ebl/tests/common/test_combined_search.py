from unittest.mock import Mock

import pytest

from ebl.corpus.infrastructure.corpus_search_aggregations import CorpusPatternMatcher
from ebl.fragmentarium.infrastructure.canonical_signs import QUERY_COLLATION
from ebl.fragmentarium.infrastructure.fragment_pattern_matcher import PatternMatcher
from ebl.transliteration.domain.transliteration_query import Step


PATTERN = ((Step("sign", "A"),),)


@pytest.mark.parametrize(
    "signs,lemmas", [(False, ["word"]), (True, ["word"]), (True, ["word", "two"])]
)
def test_lemma_edit_rechecks_count_and_offsets(
    database, fragment_repository, monkeypatch, signs, lemmas
):
    database.fragments.insert_one(
        {
            "_id": "X.1",
            "signs": "A\nB\nB",
            "text": {
                "lines": [{"type": "Surface"}]
                + [
                    {"type": "TextLine", "content": [{"uniqueLemma": [term]}]}
                    for term in ("other", "word", "two")
                ]
            },
        }
    )
    read_page = fragment_repository._find_fragment_query_summary_data
    reads = []

    def race(items, **kwargs):
        reads.append(items)
        if items:
            database.fragments.update_one(
                {}, {"$set": {"text.lines.2.content.0.uniqueLemma": ["three"]}}
            )
        return read_page(items, **kwargs)

    monkeypatch.setattr(fragment_repository, "_find_fragment_query_summary_data", race)
    page = fragment_repository.query(
        {
            "lemmas": lemmas,
            "limit": 1,
            **({"transliteration": PATTERN} if signs else {}),
        }
    )
    assert len(reads) == 2
    assert sorted(reads[0][0]["matchingLines"]) == ([1] if signs else []) + list(
        range(2, 2 + len(lemmas))
    )
    assert page.total_documents == page.match_count_total == 0


def test_sign_and_lemma_union_preserves_source_line_positions(database):
    query = {"lemmas": ["word"], "transliteration": PATTERN, "limit": 1}

    def line(term):
        return {"type": "TextLine", "content": [{"uniqueLemma": [term]}]}

    for i, (signs, term) in enumerate(
        [("A\nB", "word"), ("B\nB", "word"), ("A\nA", "other")]
    ):
        database.fragments.insert_one(
            {
                "_id": f"X.{i}",
                "signs": signs,
                "text": {"lines": [{"type": "Surface"}, line("other"), line(term)]},
            }
        )
        database.chapters.insert_one(
            {
                "name": str(i),
                "textId": {"genre": "L", "category": 1, "index": i + 1},
                "stage": "Old Babylonian",
                "manuscripts": [{"id": 1}],
                "signs": [signs],
                "lines": [
                    {
                        "variants": [
                            {
                                "manuscripts": [
                                    {"manuscriptId": 1, "line": line("other")}
                                ]
                            }
                        ]
                    },
                    {
                        "variants": [
                            {"manuscripts": [{"manuscriptId": 1, "line": line(term)}]},
                            {
                                "reconstruction": [{"uniqueLemma": [term]}],
                                "manuscripts": [],
                            },
                        ]
                    },
                ],
            }
        )
    library = next(
        database.fragments.aggregate(
            PatternMatcher(query, Mock()).build_pipeline(), collation=QUERY_COLLATION
        )
    )
    assert library["totalDocuments"] == 1
    assert library["matchCountTotal"] == 2
    assert sorted(library["items"][0]["matchingLines"]) == [1, 2]
    corpus = next(
        database.chapters.aggregate(
            CorpusPatternMatcher(query).build_pipeline(), collation=QUERY_COLLATION
        )
    )
    assert corpus["totalChapters"] == 1
    assert corpus["matchCountTotal"] == 3
    assert corpus["items"][0]["lines"] == [0, 1, 1]
    assert corpus["items"][0]["variants"] == [0, 0, 1]
