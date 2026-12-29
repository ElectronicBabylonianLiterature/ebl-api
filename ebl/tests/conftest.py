import os
import uuid
from typing import Iterator

import attr
import pytest

from falcon import testing
from falcon_auth import NoneAuthBackend
from falcon_caching import Cache
from pymongo import MongoClient
from pymongo.database import Database

import ebl.app
from ebl.changelog import Changelog
from ebl.users.domain.user import Guest, User
from ebl.users.infrastructure.auth0 import Auth0User
from ebl.tests.mongo_replica_set import transactional_client


@pytest.fixture
def legacy_photo_routes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LEGACY_PHOTOS_ENABLED", "true")


@pytest.fixture(scope="session")
def mongo_client() -> MongoClient:
    if os.getenv("CI") == "true":
        return MongoClient(os.environ["MONGODB_URI"])
    else:
        os.environ.setdefault("PYMONGOIM__OPERATING_SYSTEM", "ubuntu")
        os.environ.setdefault("PYMONGOIM__OS_VERSION", "20")

        from pymongo_inmemory import MongoClient as InMemoryMongoClient

        return InMemoryMongoClient()


@pytest.fixture
def database(mongo_client: MongoClient):
    database = str(uuid.uuid4())
    yield mongo_client[database]
    mongo_client.drop_database(database)


@pytest.fixture(scope="session")
def transactional_mongo_client(mongo_client: MongoClient) -> Iterator[MongoClient]:
    with transactional_client(mongo_client) as client:
        yield client


@pytest.fixture
def transactional_database(
    transactional_mongo_client: MongoClient,
) -> Iterator[Database]:
    database = transactional_mongo_client[f"transaction_test_{uuid.uuid4().hex}"]
    yield database
    transactional_mongo_client.drop_database(database.name)


@pytest.fixture
def changelog(database):
    return Changelog(database)


@pytest.fixture
def user() -> User:
    return Auth0User(
        {
            "scope": " ".join(
                [
                    "read:words",
                    "write:words",
                    "transliterate:fragments",
                    "lemmatize:fragments",
                    "annotate:fragments",
                    "read:CAIC-fragments",
                    "read:SIPPARLIBRARY-fragments",
                    "read:ITALIANNINEVEH-fragments",
                    "read:URUKLBU-fragments",
                    "read:WGL-folios",
                    "read:bibliography",
                    "check:bibliography_duplicates",
                    "export:bibliography",
                    "write:bibliography",
                    "read:texts",
                    "write:texts",
                    "create:texts",
                ]
            )
        },
        lambda: {
            "name": "test.user@example.com",
            "https://ebabylon.org/eblName": "User",
        },
    )


@pytest.fixture
def client(context):
    api = ebl.app.create_app(context)
    return testing.TestClient(api)


@pytest.fixture
def guest_client(context):
    return testing.TestClient(
        ebl.app.create_app(attr.evolve(context, auth_backend=NoneAuthBackend(Guest)))
    )


@pytest.fixture
def cached_client(context):
    api = ebl.app.create_app(
        attr.evolve(
            context,
            cache=Cache(config={"CACHE_TYPE": "simple"}),
        )
    )
    return testing.TestClient(api)
