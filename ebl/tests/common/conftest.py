import pytest
from pymongo.write_concern import WriteConcern


@pytest.fixture
def replica(database, monkeypatch):
    if not database.command("hello").get("setName"):
        pytest.skip("Change streams require a replica set")
    monkeypatch.setenv("EBL_SEARCH_SNAPSHOTS", "1")
    monkeypatch.setattr("ebl.common.query.search_snapshot.MAJORITY_WAIT_SECONDS", 5)
    return database.with_options(write_concern=WriteConcern("majority"))
