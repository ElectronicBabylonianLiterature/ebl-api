import json

import falcon
import pytest
from falcon import testing

from ebl.common.domain.scopes import Scope, fragment_read_scopes
from ebl.fragmentarium.application.fragmentarium import Fragmentarium
from ebl.fragmentarium.infrastructure.mongo_fragment_repository import (
    MongoFragmentRepository,
)
from ebl.schemas import ScopeField
from ebl.fragmentarium.web.dtos import create_response_dto
from ebl.tests.factories.fragment import FragmentFactory


@pytest.mark.parametrize(
    "parameters",
    [
        {
            "currentScopes": [],
            "newScopes": [Scope.READ_CAIC_FRAGMENTS],
        },
        {
            "currentScopes": [Scope.READ_CAIC_FRAGMENTS],
            "newScopes": [
                Scope.READ_ITALIANNINEVEH_FRAGMENTS,
                Scope.READ_CAIC_FRAGMENTS,
            ],
        },
        {
            "currentScopes": [Scope.READ_CAIC_FRAGMENTS],
            "newScopes": [],
        },
    ],
)
def test_update_scopes(client, fragmentarium, user, parameters):
    fragment = FragmentFactory.build(authorized_scopes=parameters["currentScopes"])
    fragment_number = fragmentarium.create(fragment)
    updates = {"authorized_scopes": parameters["newScopes"]}
    json_updates = {
        "authorized_scopes": [
            ScopeField()._serialize_enum(scope)
            for scope in parameters["newScopes"]
            if scope
        ]
    }
    post_result = client.simulate_post(
        f"/fragments/{fragment_number}/scopes", body=json.dumps(json_updates)
    )
    expected_json = {
        **create_response_dto(
            fragment.set_scopes(updates["authorized_scopes"]),
            user,
            fragment.number == "K.1",
            [],
        )
    }
    assert post_result.status == falcon.HTTP_OK
    assert post_result.json == expected_json

    get_result = client.simulate_get(f"/fragments/{fragment_number}")
    assert get_result.json == {**expected_json, "realiaInfo": []}


def test_update_scopes_invalid_scope(client, fragmentarium):
    fragment = FragmentFactory.build()
    fragment_number = fragmentarium.create(fragment)

    post_result = client.simulate_post(
        f"/fragments/{fragment_number}/scopes",
        body=json.dumps({"authorized_scopes": ["not-a-scope"]}),
    )

    assert post_result.status == falcon.HTTP_UNPROCESSABLE_ENTITY


def _fragment_json(client: testing.TestClient, fragment_number: str) -> object:
    result = client.simulate_get(f"/fragments/{fragment_number}")
    assert isinstance(result, testing.Result)
    return result.json


def test_update_scopes_rejects_non_fragment_scope(
    client: testing.TestClient,
    fragmentarium: Fragmentarium,
    fragment_repository: MongoFragmentRepository,
) -> None:
    fragment = FragmentFactory.build(authorized_scopes=[Scope.READ_CAIC_FRAGMENTS])
    fragment_number = fragmentarium.create(fragment)
    before = _fragment_json(client, fragment_number)

    post_result = client.simulate_post(
        f"/fragments/{fragment_number}/scopes",
        body=json.dumps({"authorized_scopes": ["read:ARNAUD-media"]}),
    )

    assert post_result.status == falcon.HTTP_UNPROCESSABLE_ENTITY
    assert _fragment_json(client, fragment_number) == before
    stored = fragment_repository.query_by_museum_number(fragment.number)
    assert stored.authorized_scopes == [Scope.READ_CAIC_FRAGMENTS]


@pytest.mark.parametrize(
    "scope",
    [Scope.READ_ARNAUD_MEDIA, Scope.READ_WGL_FOLIOS, Scope.TRANSLITERATE_FRAGMENTS],
)
def test_set_scopes_rejects_non_fragment_read_scopes(scope: Scope) -> None:
    with pytest.raises(ValueError, match="Not a fragment read scope"):
        FragmentFactory.build().set_scopes([Scope.READ_CAIC_FRAGMENTS, scope])


def test_fragment_read_scopes() -> None:
    assert Scope.READ_CAIC_FRAGMENTS.is_fragment_read_scope
    assert not Scope.READ_ARNAUD_MEDIA.is_fragment_read_scope
    assert not Scope.TRANSLITERATE_FRAGMENTS.is_fragment_read_scope


def test_fragment_read_scopes_returns_a_list_of_valid_scopes() -> None:
    scopes = (scope for scope in [Scope.READ_CAIC_FRAGMENTS])
    assert fragment_read_scopes(scopes) == [Scope.READ_CAIC_FRAGMENTS]
