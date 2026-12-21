from unittest.mock import Mock

import falcon
import pytest
from bson.code import Code

from ebl.common.domain.scopes import Scope
from ebl.fragmentarium.domain.fragment import Fragment
from ebl.fragmentarium.infrastructure.canonical_signs import (
    QUERY_COLLATION,
    stored_with_signs,
)
from ebl.fragmentarium.infrastructure.fragment_pattern_matcher import PatternMatcher
from ebl.fragmentarium.infrastructure.fragment_position_index import (
    build_fragment_index,
    fragment_page,
)
from ebl.fragmentarium.infrastructure.mongo_fragment_repository_get_summary import (
    FragmentPageChanged,
)
from ebl.tests.factories.fragment import TransliteratedFragmentFactory
from ebl.transliteration.domain.museum_number import MuseumNumber
from ebl.transliteration.domain.atf_parsers.lark_parser import parse_atf_lark
from ebl.transliteration.domain.tokens import NullSignsCollectingVisitor
from ebl.transliteration.domain.transliteration_query import Step, TransliterationQuery


@pytest.mark.parametrize(
    "scopes, warm", [((), False), ((), True), ((Scope.READ_CAIC_FRAGMENTS,), False)]
)
def test_visibility_change_recomputes_counts_and_page(
    fragment_repository, database, monkeypatch, scopes, warm
):
    for i in range(2):
        fragment = TransliteratedFragmentFactory.build(
            number=MuseumNumber.of(f"X.{i + 1}"), authorized_scopes=scopes
        )
        fragment_repository.create(fragment, sort_key=i)
    if warm:
        index = build_fragment_index(database.fragments)
        monkeypatch.setattr(fragment_repository._positions, "current", lambda: index)

    read_page = fragment_repository._find_fragment_query_summary_data
    hydrated = []

    def race(items, **kwargs):
        if not hydrated:
            database.fragments.update_one(
                {"_id": items[0]["_id"]},
                {
                    "$set": {
                        "authorizedScopes": [str(Scope.READ_ITALIANNINEVEH_FRAGMENTS)],
                        "description": "restricted",
                    }
                },
            )
        page = read_page(items, **kwargs)
        hydrated.append(list(page))
        return page

    monkeypatch.setattr(fragment_repository, "_find_fragment_query_summary_data", race)
    page = fragment_repository.query({"transliteration": ["X"], "limit": 1}, scopes)
    assert hydrated[0] == []
    assert len(hydrated) == 2
    assert len(page.items) == page.total_documents == 1
    assert page.match_count_total == page.items[0].match_count == 2
    assert page.items[0].description != "restricted"


@pytest.mark.parametrize("warm", [False, True])
def test_changed_stream_recomputes_counts_before_hydration(
    fragment_repository, database, monkeypatch, warm: bool
):
    fragment_repository.create(
        TransliteratedFragmentFactory.build(authorized_scopes=())
    )
    if warm:
        index = build_fragment_index(database.fragments)
        monkeypatch.setattr(
            fragment_repository._positions, "current", Mock(side_effect=[index, None])
        )
    read_page = fragment_repository._find_fragment_query_summary_data

    def race(items, **kwargs):
        if items:
            database.fragments.update_one(
                {"_id": items[0]["_id"]}, {"$set": {"signs": "A"}}
            )
        return read_page(items, **kwargs)

    monkeypatch.setattr(fragment_repository, "_find_fragment_query_summary_data", race)
    page = fragment_repository.query({"transliteration": ["X"], "limit": 1})
    assert page.total_documents == page.match_count_total == 0
    assert not page.items


def test_repeated_scope_changes_fail_closed_after_one_retry(
    fragment_repository, monkeypatch
):
    fragment_repository.create(TransliteratedFragmentFactory.build())
    missing = Mock(return_value={})
    monkeypatch.setattr(
        fragment_repository, "_find_fragment_query_summary_data", missing
    )
    with pytest.raises(FragmentPageChanged):
        fragment_repository.query({"limit": 1})
    assert missing.call_count == 2


def test_repeated_page_conflicts_return_retryable_error(
    client, fragment_repository, monkeypatch
):
    fragment_repository.create(
        TransliteratedFragmentFactory.build(authorized_scopes=())
    )
    monkeypatch.setattr(
        fragment_repository, "_find_fragment_query_summary_data", Mock(return_value={})
    )
    response = client.simulate_get("/fragments/query", params={"limit": "1"})
    assert response.status == falcon.HTTP_CONFLICT
    assert "retry" in response.json["description"]


def test_fragment_index_and_mongo_agree_on_malformed_streams_and_line_tags(database):
    for i, signs in enumerate(["A", Code("A"), ["A"], "A"]):
        database.fragments.insert_one(
            {
                "_id": f"X.{i}",
                "museumNumber": {"number": str(i)},
                "signs": signs,
                "text": {
                    "lines": [{}, {"type": "Text-Line" if i == 3 else "TextLine"}]
                },
            }
        )
    lines = ((Step("sign", "A"),),)
    query = {"transliteration": lines, "limit": 1}
    expected = next(
        database.fragments.aggregate(
            PatternMatcher(query, Mock()).build_pipeline(),
            collation=QUERY_COLLATION,
        )
    )
    assert expected["totalDocuments"] == 1
    assert expected["items"][0]["matchingLines"] == [1]
    assert (
        fragment_page(build_fragment_index(database.fragments), lines, query)
        == expected
    )


@pytest.mark.parametrize("with_signs", [True, False])
def test_changed_project_recomputes_filtered_page(
    fragment_repository, database, monkeypatch, with_signs: bool
) -> None:
    fragment_repository.create(
        TransliteratedFragmentFactory.build(authorized_scopes=())
    )
    database.fragments.update_one({}, {"$set": {"projects": ["CAIC"]}})
    read_page = fragment_repository._find_fragment_query_summary_data
    page_sizes = []

    def race(items, **kwargs):
        page_sizes.append(len(items))
        if items:
            database.fragments.update_one({}, {"$set": {"projects": []}})
        return read_page(items, **kwargs)

    monkeypatch.setattr(fragment_repository, "_find_fragment_query_summary_data", race)
    query: dict = {"project": "CAIC", "limit": 1}
    if with_signs:
        query["transliteration"] = ["X"]
    page = fragment_repository.query(query)
    assert page_sizes == [1, 0]
    assert page.total_documents == page.match_count_total == 0
    assert not page.items


@pytest.mark.parametrize("indexed", [False, True])
@pytest.mark.parametrize("width", [1, 2])
def test_counts_only_complete_source_windows(database, indexed, width):
    for number, length in enumerate([width - 1, width + 1]):
        database.fragments.insert_one(
            stored_with_signs(
                {
                    "_id": f"K.{number}",
                    "museumNumber": {"number": str(number)},
                    "_sortKey": number,
                    "signs": "A\nA\nA\nA",
                    "text": {
                        "lines": [{"type": "Surface"}]
                        + [{"type": "TextLine"} for _ in range(length)]
                    },
                }
            )
        )
    lines = ((Step("sign", "A"),),) * width
    query = {"transliteration": lines, "limit": 1}
    pipeline = PatternMatcher(query, Mock(), indexed=indexed).build_pipeline()
    page = next(database.fragments.aggregate(pipeline, collation=QUERY_COLLATION))
    assert page["totalDocuments"] == 1
    assert page["matchCountTotal"] == 2
    [item] = page["items"]
    assert item["_id"] == "K.1"
    assert item["matchCount"] == 2
    assert item["matchingLines"] == ([1, 2] if width == 1 else [1, 2, 2, 3])
    assert fragment_page(build_fragment_index(database.fragments), lines, query) == page


def test_fragment_does_not_return_the_first_line_of_an_incomplete_match():
    fragment = Fragment(
        number=MuseumNumber.of("K.1"), text=parse_atf_lark("1. ku"), signs="A\nB"
    )
    query = TransliterationQuery("?\n?", NullSignsCollectingVisitor())
    assert not fragment.get_matching_lines(query).text_lines
