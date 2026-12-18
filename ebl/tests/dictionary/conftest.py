from typing import Iterator
from uuid import uuid4

import pytest
from pymongo import MongoClient
from pymongo.database import Database


@pytest.fixture
def dictionary_transaction_database(
    transactional_mongo_client: MongoClient,
) -> Iterator[Database]:
    name = f"dictionary_test_{uuid4().hex}"
    yield transactional_mongo_client[name]
    transactional_mongo_client.drop_database(name)
