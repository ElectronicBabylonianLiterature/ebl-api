import json
from typing import Dict, cast

import falcon
import pytest
from falcon import testing

from ebl.realia.infrastructure.mongo_realia_repository import MongoRealiaRepository
from ebl.realia.web.realia_search_parameters import DEFAULT_LIMIT, MAXIMUM_LIMIT
from ebl.tests.realia.realia_repository_helpers import insert_minimal, insert_stored

SUMMARY = {
    "_id": "Löwe",
    "realiaId": "realia_000001",
    "relatedTerms": ["lion"],
    "type": ["Fauna"],
    "wikidataId": ["Q140"],
    "referenceType": ["RlA"],
    "reallexikonCount": 1,
    "afoRegisterCount": 2,
    "eblRealiaCount": 0,
    "referenceCount": 0,
}


def _search(client: testing.TestClient, parameters: Dict[str, str]) -> testing.Result:
    return cast(testing.Result, client.simulate_get("/realia", params=parameters))


@pytest.fixture
def lion(realia_repository: MongoRealiaRepository) -> None:
    insert_stored(
        realia_repository,
        {
            "_id": "Löwe",
            "realiaId": "realia_000001",
            "relatedTerms": ["lion"],
            "type": ["Fauna"],
            "wikidataId": ["Q140"],
            "referenceType": ["RlA"],
            "reallexikon": [{"id": "1", "title": "Löwe", "reference": None}],
            "afoRegister": [{"mainWord": "Löwe"}, {"mainWord": "Löwin"}],
        },
    )


@pytest.mark.parametrize(
    "parameters", [{"limit": "5"}, {"offset": "0"}, {"limit": "5", "offset": "0"}]
)
def test_page_of_short_entries(
    lion: None, client: testing.TestClient, parameters: Dict[str, str]
) -> None:
    result = _search(client, {"query": "lion", **parameters})

    assert result.status == falcon.HTTP_OK
    assert result.json == {"total": 1, "entries": [SUMMARY]}


def test_answer_without_paging_parameters_stays_a_list_of_whole_entries(
    lion: None, client: testing.TestClient
) -> None:
    result = _search(client, {"query": "lion"})
    entries = json.loads(result.text)

    assert result.status == falcon.HTTP_OK
    assert [entry["_id"] for entry in entries] == ["Löwe"]
    assert [item["mainWord"] for item in entries[0]["afoRegister"]] == [
        "Löwe",
        "Löwin",
    ]


@pytest.mark.parametrize(
    "parameters,expected",
    [
        ({"offset": "0"}, DEFAULT_LIMIT),
        ({"limit": "1000"}, MAXIMUM_LIMIT),
        ({"limit": "2"}, 2),
        ({"limit": "60", "offset": "100"}, MAXIMUM_LIMIT + 5 - 100),
    ],
)
def test_number_of_entries_in_a_page(
    realia_repository: MongoRealiaRepository,
    client: testing.TestClient,
    parameters: Dict[str, str],
    expected: int,
) -> None:
    for index in range(MAXIMUM_LIMIT + 5):
        insert_minimal(realia_repository, f"Lion {index:03d}")

    result = _search(client, {"query": "Lion", **parameters})

    page = json.loads(result.text)
    assert page["total"] == MAXIMUM_LIMIT + 5
    assert len(page["entries"]) == expected


@pytest.mark.parametrize(
    "parameters", [{"limit": "0"}, {"limit": "many"}, {"offset": "-1"}]
)
def test_invalid_paging_parameters(
    client: testing.TestClient, parameters: Dict[str, str]
) -> None:
    result = _search(client, {"query": "Lion", **parameters})

    assert result.status == falcon.HTTP_BAD_REQUEST


@pytest.mark.parametrize("query", ["", '"', "'"])
def test_empty_pattern(
    realia_repository: MongoRealiaRepository,
    client: testing.TestClient,
    query: str,
) -> None:
    insert_minimal(realia_repository, "Lion")

    assert _search(client, {"query": query}).json == []
    assert _search(client, {"query": query, "limit": "5"}).json == {
        "total": 0,
        "entries": [],
    }
