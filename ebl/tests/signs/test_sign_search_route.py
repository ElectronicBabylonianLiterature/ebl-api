import copy
from typing import cast

import attr
import falcon
from falcon import testing
import pytest

from ebl.transliteration.application.sign_repository import SignRepository
from ebl.signs.infrastructure.mongo_sign_repository import SignDtoSchema
from ebl.transliteration.domain.sign import Fossey, Sign, SignListRecord, SignName


def test_signs_get(client: testing.TestClient, sign_repository: SignRepository) -> None:
    sign = Sign(
        name=SignName("test"),
        fossey=[
            Fossey(
                sign="""<svg height="10" width="10">
                <circle cx="5" cy="5" r="4" stroke="black" stroke-width="3" fill="red" />
                </svg> """
            ),
            Fossey(number=1),
        ],
    )
    sign_repository.create(sign)
    result = cast(testing.Result, client.simulate_get(f"/signs/{sign.name}"))

    assert result.json == SignDtoSchema().dump(
        attr.evolve(
            sign,
            fossey=[
                Fossey(
                    sign="""<svg height="10" width="10">
                <circle cx="5" cy="5" r="4" stroke="black" stroke-width="3" fill="red" />
                </svg> """
                ),
                Fossey(number=1),
            ],
        )
    )

    assert result.status == falcon.HTTP_OK


def test_signs_not_found(client):
    result = client.simulate_get("/words/not found")

    assert result.status == falcon.HTTP_NOT_FOUND


sign_data = {
    "lists": [{"name": "ABZ", "number": "377n1"}],
    "logograms": [
        {
            "logogram": "P₂",
            "atf": "P₂",
            "wordId": ["lemmatu I"],
            "schrammLogogramme": "P₂",
            "unicode": "",
        }
    ],
    "fossey": [],
    "mesZl": "",
    "LaBaSi": "",
    "reverseOrder": "",
    "name": "P₂",
    "unicode": [74865],
    "values": [{"subIndex": 1, "value": ":"}],
    "sortKeys": {
        "neoAssyrianOnset": [1, 2],
        "neoBabylonianOnset": [1, 2],
        "neoAssyrianOffset": [1, 2],
        "neoBabylonianOffset": [1, 2],
    },
}

sign_data2 = copy.deepcopy(sign_data)
sign_data2["logograms"] = [
    {
        "logogram": "P₂",
        "atf": "P₂",
        "wordId": ["lemmatu I"],
        "schrammLogogramme": "P₂",
        "unicode": "?",
    }
]


@pytest.mark.parametrize(
    "params, expected",
    [
        (
            {"listsName": "ABZ", "listsNumber": "377n1"},
            [sign_data],
        ),
        (
            {"value": ":", "subIndex": "1"},
            [sign_data],
        ),
        (
            {"value": ":", "isIncludeHomophones": "true", "subIndex": "2"},
            [sign_data],
        ),
        (
            {"value": "ku", "subIndex": "1", "isComposite": "true"},
            [sign_data],
        ),
        (
            {"wordId": "lemmatu I"},
            [sign_data2],
        ),
    ],
)
def test_signs_search_route(params, expected, client, sign_repository, signs):
    for sign in signs:
        sign_repository.create(sign)
    get_result = client.simulate_get("/signs", params=params)
    assert get_result.status == falcon.HTTP_OK
    assert get_result.json == expected


def test_signs_search_route_error(client, sign_repository, signs):
    for sign in signs:
        sign_repository.create(sign)
    get_result = client.simulate_get("/signs", params={"signs": "P₂"})
    assert get_result.status == falcon.HTTP_UNPROCESSABLE_ENTITY


def test_all_signs_route(client, sign_repository, signs):
    for sign in signs:
        sign_repository.create(sign)
    get_result = client.simulate_get("/signs/all")
    assert get_result.status == falcon.HTTP_OK
    assert get_result.json == sorted([sign.name for sign in signs])


def test_list_all_returns_the_sign_names(client, sign_repository, signs) -> None:
    for sign in signs:
        sign_repository.create(sign)

    result = client.simulate_get("/signs", params={"listAll": "true"})

    assert result.status == falcon.HTTP_OK
    assert sorted(result.json) == sorted(sign.name for sign in signs)


def test_list_all_with_any_other_parameter_is_not_a_listing(client) -> None:
    result = client.simulate_get("/signs", params={"listAll": "true", "value": "ku"})

    assert result.status == falcon.HTTP_UNPROCESSABLE_ENTITY


def test_a_non_numeric_sub_index_is_unprocessable(client) -> None:
    result = client.simulate_get("/signs", params={"value": "ku", "subIndex": "abc"})

    assert result.status == falcon.HTTP_UNPROCESSABLE_ENTITY
    assert "has to be a number" in result.json["description"]


@pytest.mark.parametrize(
    "query_string",
    [
        "listsName=LAK&listsName=ABZ&listsNumber=93",
        "listsName=LAK&listsNumber=93&listsNumber=94",
    ],
)
def test_repeated_list_parameters_are_unprocessable(client, query_string) -> None:
    result = client.simulate_get("/signs", query_string=query_string)

    assert result.status == falcon.HTTP_UNPROCESSABLE_ENTITY


def test_list_parameters_as_single_values(client, sign_repository) -> None:
    sign = Sign(SignName("KUR"), lists=(SignListRecord("LAK", "093a"),))
    sign_repository.create(sign)

    result = client.simulate_get("/signs", query_string="listsName=LAK&listsNumber=93")

    assert result.status == falcon.HTTP_OK
    assert result.json == [SignDtoSchema().dump(sign)]
