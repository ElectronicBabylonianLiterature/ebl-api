import pytest
from pymongo.collation import Collation
from pymongo.database import Database

from ebl.common.query.query_result import LemmaQueryType
from ebl.corpus.infrastructure.corpus_lemma_matcher import CorpusLemmaMatcher


def test_create_chapter_prefilter_for_or_query_type() -> None:
    matcher = CorpusLemmaMatcher(["lemma-a", "lemma-b"], LemmaQueryType.OR)

    assert matcher._create_chapter_prefilter() == {
        "$or": [
            {
                "lines.variants.reconstruction.uniqueLemma": {
                    "$in": ["lemma-a", "lemma-b"]
                }
            },
            {
                "lines.variants.manuscripts.line.content.uniqueLemma": {
                    "$in": ["lemma-a", "lemma-b"]
                }
            },
        ]
    }


def test_create_chapter_prefilter_for_and_query_type() -> None:
    matcher = CorpusLemmaMatcher(["lemma-a", "lemma-b"], LemmaQueryType.AND)

    assert matcher._create_chapter_prefilter() == {
        "$and": [
            {
                "$or": [
                    {"lines.variants.reconstruction.uniqueLemma": "lemma-a"},
                    {"lines.variants.manuscripts.line.content.uniqueLemma": "lemma-a"},
                ]
            },
            {
                "$or": [
                    {"lines.variants.reconstruction.uniqueLemma": "lemma-b"},
                    {"lines.variants.manuscripts.line.content.uniqueLemma": "lemma-b"},
                ]
            },
        ]
    }


def test_line_query_omits_match_count_when_disabled() -> None:
    matcher = CorpusLemmaMatcher(["lemma-a"], LemmaQueryType.LINE)

    pipeline = matcher.build_pipeline(count_matches_per_item=False)

    assert "matchCount" not in pipeline[-2]["$group"]
    assert "matchCount" not in pipeline[-1]["$project"]


def test_line_query_includes_match_count_when_enabled() -> None:
    matcher = CorpusLemmaMatcher(["lemma-a"], LemmaQueryType.LINE)

    pipeline = matcher.build_pipeline(count_matches_per_item=True)

    assert pipeline[-2]["$group"]["matchCount"] == {"$sum": 1}
    assert pipeline[-1]["$project"]["matchCount"] is True


def word(*lemmas: str) -> dict:
    return {"uniqueLemma": list(lemmas)} if lemmas else {"type": "Word"}


def variant(reconstruction: list[dict], *manuscripts: list[dict]) -> dict:
    return {
        "reconstruction": reconstruction,
        "manuscripts": [{"line": {"content": stream}} for stream in manuscripts],
    }


@pytest.mark.parametrize(
    "separator",
    [
        "Caesura",
        "MetricalFootSeparator",
        "EgyptianMetricalFeetSeparator",
        "LineBreak",
        "Divider",
        "LanguageShift",
        "Tabulation",
        "Column",
        "CommentaryProtocol",
    ],
)
def test_phrase_matches_across_separators_without_skipping_unlemmatized_words(
    database: Database, separator: str
) -> None:
    first, second = word("lemma-a"), word("lemma-b")
    separated = [first, {"type": separator}, second]
    interrupted_word = [first, {"type": "Word", "uniqueLemma": []}, second]
    interrupted_gap = [first, {"type": "UnknownNumberOfSigns"}, second]
    broken_away = [first, {"type": "BrokenAway"}, second]
    database.chapters.insert_one(
        {
            "name": "Chapter",
            "stage": "Standard Babylonian",
            "textId": {"genre": "L", "category": 1, "index": 1},
            "lines": [
                {"variants": [variant(separated)]},
                {"variants": [variant([], separated)]},
                {"variants": [variant(interrupted_word), variant([], interrupted_gap)]},
                {"variants": [variant([], broken_away)]},
            ],
        }
    )
    matcher = CorpusLemmaMatcher(["lemma-a", "lemma-b"], LemmaQueryType.PHRASE)
    (chapter,) = list(database.chapters.aggregate(matcher.build_pipeline()))

    assert chapter["lines"] == [0, 1]
    assert chapter["matchCount"] == 2


@pytest.mark.parametrize(
    "pattern,expected_locations",
    [
        (["ina I", "ina I"], [(1, 0), (2, 1), (3, 0)]),
        (["ina I", "ana I"], [(3, 0)]),
        (["ina I", "ina I", "ina I"], [(1, 0)]),
        (["missing"], []),
        ([], []),
    ],
)
def test_phrase_matches_original_word_positions(
    database: Database, pattern: list[str], expected_locations: list[tuple[int, int]]
) -> None:
    ina, ana, ambiguous = word("ina I"), word("ana I"), word("ina I", "ana I")
    variants_by_line = [
        [variant([], [ina], [ina]), variant([ina, word(), ina])],
        [variant([ina, ina, ina], [ina, ina], [ina, ina])],
        [variant([ambiguous]), variant([ana], [word("ina? I"), ina])],
        [variant([ina, ambiguous]), variant([word("ina II"), ina])],
        [variant([ina]), variant([ina])],
        [variant([ina])],
        [variant([ina])],
    ]
    database.chapters.insert_one(
        {
            "name": "Chapter",
            "stage": "Standard Babylonian",
            "textId": {"genre": "L", "category": 1, "index": 1},
            "lines": [{"variants": variants} for variants in variants_by_line],
            "sections": [{"lines": [{"variants": [variant([ina, ina])]}]}],
        }
    )
    matcher = CorpusLemmaMatcher(pattern, LemmaQueryType.PHRASE)
    results = list(
        database.chapters.aggregate(
            matcher.build_pipeline(),
            collation=Collation(locale="en", numericOrdering=True, alternate="shifted"),
        )
    )
    if expected_locations:
        (chapter,) = results
        assert chapter["lines"] == [line for line, _ in expected_locations]
        assert chapter["variants"] == [variant for _, variant in expected_locations]
        assert chapter["matchCount"] == len(expected_locations)
    else:
        assert results == []
