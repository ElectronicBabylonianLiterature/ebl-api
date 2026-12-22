from unittest.mock import patch

import falcon
import pytest
from falcon import testing
from pymongo.database import Database
from pymongo.write_concern import WriteConcern

from ebl.common.domain.period import Period
from ebl.common.domain.scopes import Scope
from ebl.fragmentarium.domain.fragment import Fragment, Script
from ebl.fragmentarium.infrastructure.mongo_fragment_repository import (
    MongoFragmentRepository,
)
from ebl.tests.factories.fragment import TransliteratedFragmentFactory
from ebl.tests.fragmentarium.fragment_query_preview_test_helpers import numbered_atf
from ebl.tests.fragmentarium.fragment_query_test_helpers import (
    query_result_of,
    query_summary_of,
)
from ebl.transliteration.application.sign_repository import SignRepository
from ebl.transliteration.domain.atf_parsers.lark_parser import parse_atf_lark
from ebl.transliteration.domain.museum_number import MuseumNumber
from ebl.transliteration.domain.sign import Sign, SignName, Value


@pytest.fixture
def database(
    transactional_database: Database, monkeypatch: pytest.MonkeyPatch
) -> Database:
    monkeypatch.setenv("EBL_SEARCH_SNAPSHOTS", "1")
    monkeypatch.setattr("ebl.common.query.search_snapshot.MAJORITY_WAIT_SECONDS", 5)
    return transactional_database.with_options(write_concern=WriteConcern("majority"))


def _fragment(number: str, lines: int, scopes: tuple[Scope, ...] = ()) -> Fragment:
    return TransliteratedFragmentFactory.build(
        number=MuseumNumber.of(number),
        script=Script(Period.LATE_BABYLONIAN),
        authorized_scopes=scopes,
        text=parse_atf_lark(numbered_atf(lines, "ku")),
        signs="\n".join(["KU"] * lines),
    )


def _second_page(client: testing.TestClient) -> testing.Result:
    response = client.simulate_get(
        "/fragments/query",
        params={
            "transliteration": "ku\nku",
            "limit": "1",
            "offset": "1",
            "count": "exact",
        },
    )
    assert isinstance(response, testing.Result)
    assert response.status == falcon.HTTP_OK
    return response


def test_guest_page_uses_warm_snapshot_and_scoped_search_bypasses_it(
    guest_client: testing.TestClient,
    client: testing.TestClient,
    fragment_repository: MongoFragmentRepository,
    sign_repository: SignRepository,
) -> None:
    sign_repository.create(Sign(SignName("KU"), values=(Value("ku", 1),)))
    restricted = _fragment("X.2", 2, (Scope.READ_CAIC_FRAGMENTS,))
    overlapping = _fragment("X.3", 3)
    fragments = (_fragment("X.1", 2), restricted, overlapping, _fragment("X.4", 1))
    for order, fragment in enumerate(fragments, start=1):
        fragment_repository.create(fragment, sort_key=order)

    snapshot = fragment_repository._positions
    try:
        snapshot._warm()
        assert snapshot._index is not None
        with (
            patch.object(snapshot, "current", wraps=snapshot.current) as reads,
            patch.object(
                fragment_repository,
                "_query_mongo",
                side_effect=AssertionError("Unexpected Mongo search fallback"),
            ) as fallback,
        ):
            guest = _second_page(guest_client)
            fallback.assert_not_called()
            assert reads.call_count == 2
        assert guest.json == query_result_of(
            [query_summary_of(overlapping, matching_lines=[0, 1, 1, 2], match_count=2)],
            match_count_total=3,
            total_documents=2,
            bibliography_documents={},
        )

        with patch.object(snapshot, "current", wraps=snapshot.current) as current:
            scoped = _second_page(client)
            current.assert_not_called()
        assert scoped.json == query_result_of(
            [query_summary_of(restricted, matching_lines=[0, 1], match_count=1)],
            match_count_total=4,
            total_documents=3,
            bibliography_documents={},
        )
    finally:
        snapshot._discard()
