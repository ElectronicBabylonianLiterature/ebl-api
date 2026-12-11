from unittest.mock import Mock

import pytest
from pymongo import ReadPreference
from pymongo.collation import Collation
from pymongo.collection import Collection
from pymongo.database import Database
from pymongo.errors import AutoReconnect, ConnectionFailure, OperationFailure
from pymongo.errors import ServerSelectionTimeoutError

from ebl.fragmentarium.infrastructure import canonical_signs
from ebl.fragmentarium.infrastructure.canonical_signs import (
    CODES,
    INDEX,
    QUERY_COLLATION,
    candidate_stages,
    has_index,
    write_validator,
)
from ebl.fragmentarium.infrastructure.mongo_fragment_repository import (
    MongoFragmentRepository,
)
from ebl.io.fragments.canonical_index import set_guard
from ebl.transliteration.application.sign_repository import SignRepository
from ebl.transliteration.application.transliteration_query_factory import (
    TransliterationQueryFactory,
)
from ebl.transliteration.domain.sign import Sign, SignListRecord, SignName, Value


@pytest.fixture
def compiled_pattern(
    sign_repository: SignRepository, monkeypatch: pytest.MonkeyPatch
) -> str:
    sign_repository.create(
        Sign(
            SignName("MUNSUB"),
            lists=(SignListRecord("ABZ", "13"),),
            values=(Value("munsub", 1),),
        )
    )
    monkeypatch.setenv("EBL_CANONICAL_SIGN_READS", "ABZ13")
    return TransliterationQueryFactory(sign_repository).create("MUNSUB").regexp


@pytest.mark.parametrize(
    "incompatible_setting",
    [
        {"strength": 1},
        {"caseLevel": True},
        {"caseFirst": "upper"},
        {"maxVariable": "space"},
        {"normalization": True},
        {"backwards": True},
    ],
)
def test_readiness_and_search_require_matching_effective_collation(
    database: Database, compiled_pattern: str, incompatible_setting: dict
) -> None:
    collection = database.create_collection("fragments")
    collection.create_index(CODES, name=INDEX, collation=QUERY_COLLATION)
    set_guard(collection, ready=False)
    set_guard(collection, ready=True)
    assert candidate_stages(collection, [compiled_pattern]) == [
        {"$match": {CODES: "ABZ13"}}
    ]
    collection.drop_index(INDEX)
    collection.create_index(
        CODES,
        name=INDEX,
        collation=Collation(**QUERY_COLLATION.document, **incompatible_setting),
    )
    assert not has_index(collection)
    assert candidate_stages(collection, [compiled_pattern]) == []
    with pytest.raises(ValueError, match="compatible canonical index"):
        set_guard(collection, ready=True)


@pytest.mark.parametrize("operation", ["options", "index_information"])
@pytest.mark.parametrize("failure", [AutoReconnect, ServerSelectionTimeoutError])
def test_unreachable_metadata_fails_without_starting_search_aggregation(
    fragment_repository: MongoFragmentRepository,
    compiled_pattern: str,
    monkeypatch: pytest.MonkeyPatch,
    operation: str,
    failure: type[ConnectionFailure],
) -> None:
    collection = fragment_repository._fragment_collection
    monkeypatch.setattr(
        collection, "options", Mock(return_value={"validator": write_validator(True)})
    )
    monkeypatch.setattr(collection, operation, Mock(side_effect=failure("unavailable")))
    aggregate = Mock()
    monkeypatch.setattr(fragment_repository._fragments, "aggregate", aggregate)
    with pytest.raises(failure, match="unavailable"):
        fragment_repository.query({"transliteration": [compiled_pattern]})
    aggregate.assert_not_called()


def test_eligible_fallback_logs_once_per_reason_and_interval(
    compiled_pattern: str,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    collection = Mock(spec=Collection, read_preference=ReadPreference.PRIMARY)
    collection.options.return_value = {}
    collection.index_information.return_value = {}
    clock = Mock(return_value=0)
    monkeypatch.setattr(canonical_signs, "monotonic", clock)
    monkeypatch.setattr(canonical_signs, "_last_warning", {})
    assert candidate_stages(collection, []) == []
    assert (
        candidate_stages(collection, [compiled_pattern.replace("ABZ13", "ABZ14")]) == []
    )
    collection.options.assert_not_called()
    assert caplog.messages == []
    for _ in range(2):
        assert candidate_stages(collection, [compiled_pattern]) == []
    assert len(caplog.messages) == 1
    assert "write guard" in caplog.messages[-1]
    collection.options.return_value = {"validator": write_validator(True)}
    assert candidate_stages(collection, [compiled_pattern]) == []
    assert "index is missing or incompatible" in caplog.messages[-1]
    collection.index_information.side_effect = OperationFailure("unauthorized", 13)
    assert candidate_stages(collection, [compiled_pattern]) == []
    assert "metadata could not be inspected" in caplog.messages[-1]
    clock.return_value = canonical_signs.WARNING_INTERVAL_SECONDS
    assert candidate_stages(collection, [compiled_pattern]) == []
    assert len(caplog.messages) == 4
    assert caplog.messages[-1] == caplog.messages[-2]
