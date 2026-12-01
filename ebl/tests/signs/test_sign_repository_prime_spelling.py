import pytest
from pymongo.database import Database

from ebl.signs.infrastructure.mongo_sign_repository import (
    MongoSignRepository,
    SignSchema,
)
from ebl.transliteration.domain.sign import Sign, SignListRecord, SignName

COLLECTION = "signs"


@pytest.mark.parametrize(
    "stored,queried",
    [("146′", "146'"), ("146'", "146′"), ("146′", "146′")],
)
def test_search_by_lists_name_accepts_both_prime_spellings(
    database: Database,
    sign_repository: MongoSignRepository,
    stored: str,
    queried: str,
) -> None:
    sign = Sign(SignName("KUR"), lists=(SignListRecord("MZL", stored),))
    database[COLLECTION].insert_one(SignSchema().dump(sign))

    assert sign_repository.search_by_lists_name("MZL", queried) == [sign]
