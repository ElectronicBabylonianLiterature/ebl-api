from typing import Iterator
from uuid import uuid4

import pytest
from pymongo import MongoClient
from pymongo.database import Database

from ebl.mongo_collection import MongoCollection


@pytest.fixture
def collection(database):
    return MongoCollection(database, "collection")


@pytest.fixture
def transactional_database(
    transactional_mongo_client: MongoClient,
) -> Iterator[Database]:
    database = transactional_mongo_client[f"transaction_test_{uuid4().hex}"]
    yield database
    transactional_mongo_client.drop_database(database.name)
