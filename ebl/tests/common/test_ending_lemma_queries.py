"""A search for an ending ("-u I") must not find the word spelled alike ("u I")."""

from typing import Any, List, Sequence

import pytest
from pymongo.collation import Collation
from pymongo.database import Database

from ebl.common.query.query_result import LemmaQueryType
from ebl.corpus.infrastructure.corpus_lemma_matcher import CorpusLemmaMatcher
from ebl.corpus.infrastructure.queries import CORPUS_QUERY_COLLATION
from ebl.fragmentarium.infrastructure.fragment_lemma_matcher import LemmaMatcher
from ebl.fragmentarium.infrastructure.mongo_fragment_repository import (
    MongoFragmentRepository,
)
from ebl.fragmentarium.infrastructure.mongo_fragment_repository_get import (
    FRAGMENT_QUERY_COLLATION,
)
from ebl.tests.fragmentarium.fragment_repository_test_helpers import COLLECTION

ENDING = "-u I"
WORD = "u I"
OTHER = "ana I"
LINES: List[List[List[str]]] = [
    [[ENDING], [OTHER]],
    [[WORD], [OTHER]],
    [[WORD], [ENDING], [OTHER]],
    [[OTHER]],
]
AND, OR, LINE, PHRASE = (
    LemmaQueryType.AND,
    LemmaQueryType.OR,
    LemmaQueryType.LINE,
    LemmaQueryType.PHRASE,
)
CASES = [
    ((ENDING,), AND, [0, 2]),
    ((ENDING,), OR, [0, 2]),
    ((ENDING,), LINE, [0, 2]),
    ((WORD,), AND, [0, 1, 2]),
    ((WORD,), OR, [0, 1, 2]),
    ((WORD,), LINE, [0, 1, 2]),
    ((ENDING, OTHER), AND, [0, 1, 2, 3]),
    ((ENDING, OTHER), OR, [0, 1, 2, 3]),
    ((ENDING, OTHER), LINE, [0, 2]),
    ((WORD, OTHER), LINE, [0, 1, 2]),
    ((ENDING, OTHER), PHRASE, [0, 2]),
    ((WORD, OTHER), PHRASE, [0, 1, 2]),
    ((WORD, ENDING), PHRASE, [2]),
    ((ENDING, WORD), PHRASE, []),
]


def content(line: List[List[str]]) -> List[dict]:
    return [{"type": "Word", "uniqueLemma": lemmas} for lemmas in line]


def fragment(id_: str, lines: List[List[List[str]]]) -> dict:
    return {
        "_id": id_,
        "museumNumber": {"prefix": "K", "number": id_, "suffix": ""},
        "text": {"lines": [{"content": content(line)} for line in lines]},
    }


def chapter(name: str, lines: List[List[List[str]]], in_manuscript: bool) -> dict:
    return {
        "name": name,
        "stage": "Standard Babylonian",
        "textId": {"genre": "L", "category": 1, "index": 1},
        "lines": [
            {
                "variants": [
                    {
                        "reconstruction": [] if in_manuscript else content(line),
                        "manuscripts": [
                            {"line": {"content": content(line)}}
                            for _ in range(int(in_manuscript))
                        ],
                    }
                ]
            }
            for line in lines
        ],
    }


def run(
    database: Database, collection: str, matcher: Any, collation: Collation
) -> List[dict]:
    return list(
        database[collection].aggregate(matcher.build_pipeline(), collation=collation)
    )


@pytest.mark.parametrize("lemmas,operator,expected", CASES)
def test_fragment_lines(
    database: Database,
    lemmas: Sequence[str],
    operator: LemmaQueryType,
    expected: List[int],
) -> None:
    database[COLLECTION].insert_one(fragment("1", LINES))
    matcher = LemmaMatcher(list(lemmas), operator)

    results = run(database, COLLECTION, matcher, FRAGMENT_QUERY_COLLATION)

    assert [sorted(result["matchingLines"]) for result in results] == (
        [expected] if expected else []
    )


@pytest.mark.parametrize("in_manuscript", [True, False])
@pytest.mark.parametrize("lemmas,operator,expected", CASES)
def test_chapter_lines(
    database: Database,
    lemmas: Sequence[str],
    operator: LemmaQueryType,
    expected: List[int],
    in_manuscript: bool,
) -> None:
    database.chapters.insert_one(chapter("I", LINES, in_manuscript))
    matcher = CorpusLemmaMatcher(list(lemmas), operator)

    results = run(database, "chapters", matcher, CORPUS_QUERY_COLLATION)

    assert [result["lines"] for result in results] == ([expected] if expected else [])


@pytest.mark.parametrize("operator", [AND, OR, LINE])
@pytest.mark.parametrize("lemma,expected", [(ENDING, ["2"]), (WORD, ["1", "2"])])
def test_documents_with_only_the_word(
    database: Database, operator: LemmaQueryType, lemma: str, expected: List[str]
) -> None:
    word_only, ending_only = [[[WORD]]], [[[ENDING]]]
    database[COLLECTION].insert_many(
        [fragment("1", word_only), fragment("2", ending_only)]
    )
    database.chapters.insert_many(
        [chapter("1", word_only, True), chapter("2", ending_only, True)]
    )

    fragments = run(
        database, COLLECTION, LemmaMatcher([lemma], operator), FRAGMENT_QUERY_COLLATION
    )
    chapters = run(
        database,
        "chapters",
        CorpusLemmaMatcher([lemma], operator),
        CORPUS_QUERY_COLLATION,
    )

    assert sorted(result["_id"] for result in fragments) == expected
    assert sorted(result["name"] for result in chapters) == expected


@pytest.mark.parametrize("operator", [AND, OR, LINE])
def test_ending_uses_the_collated_lemma_index(
    database: Database,
    fragment_repository: MongoFragmentRepository,
    operator: LemmaQueryType,
) -> None:
    database[COLLECTION].insert_many(
        [
            {**fragment(str(index), [[["unrelated I"]]]), "_sortKey": index}
            for index in range(100)
        ]
    )
    fragment_repository.create_collated_lemma_index()
    pipeline = LemmaMatcher([ENDING], operator).build_pipeline()

    explanation = (
        database[COLLECTION]
        .find(pipeline[0]["$match"], collation=FRAGMENT_QUERY_COLLATION)
        .explain()
    )

    assert explanation["executionStats"]["totalDocsExamined"] == 0
    assert "COLLSCAN" not in str(explanation["queryPlanner"]["winningPlan"])
