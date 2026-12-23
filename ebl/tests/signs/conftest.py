import pytest
from pymongo.database import Database

from ebl.signs.infrastructure.mongo_mes_zl_kap2_repository import (
    COLLECTION as MES_ZL_KAP2_COLLECTION,
)
from ebl.tests.signs.mes_zl_kap2_data import DOCUMENTS as MES_ZL_KAP2_DOCUMENTS


@pytest.fixture
def mes_zl_kap2_entries(database: Database) -> None:
    database[MES_ZL_KAP2_COLLECTION].insert_many(
        [dict(document) for document in MES_ZL_KAP2_DOCUMENTS]
    )
