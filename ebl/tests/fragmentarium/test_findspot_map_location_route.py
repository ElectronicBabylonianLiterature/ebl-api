import json
from pathlib import Path
from typing import cast
from unittest.mock import Mock

import attr
import falcon
import pytest
from falcon import testing
from falcon_auth import NoneAuthBackend

import ebl.app
from ebl.common.domain.scopes import Scope
from ebl.context import Context
from ebl.fragmentarium.application import map_artifact_repository
from ebl.fragmentarium.application.map_artifact_repository import MapArtifactRepository
from ebl.fragmentarium.application.map_artifact_storage import (
    publish_artifact_set,
    read_validated_artifact,
)
from ebl.fragmentarium.application.map_location_schema import MapLocationSchema
from ebl.fragmentarium.application.map_paths import MAP_DATA_DIR
from ebl.fragmentarium.domain.findspot import Findspot
from ebl.fragmentarium.domain.map_location import MapLocation
from ebl.tests.fragmentarium.map_data_test_helpers import (
    mapping_record,
    seed_map_fragment,
    write_mappings,
)
from ebl.users.domain.user import Guest
from scripts.maps.map_curated_mappings import CuratedMappingRecord


ASSUR_POLYGONS = ("assur-bb6i-3d76dc1e02af", "assur-bc5ii-310134341079")
MAPPED_ID = 100


def _client(context: Context, directory: Path) -> testing.TestClient:
    return testing.TestClient(
        ebl.app.create_app(
            attr.evolve(
                context, map_artifact_repository=MapArtifactRepository(directory)
            )
        )
    )


def _location(client: testing.TestClient, findspot_id: object) -> testing.Result:
    return cast(
        testing.Result,
        client.simulate_get(f"/findspots/{findspot_id}/map-location"),
    )


def _json_object(result: testing.Result) -> dict:
    payload = result.json
    assert isinstance(payload, dict)
    return payload


def _publish(
    directory: Path,
    site_id: str,
    records: list[CuratedMappingRecord],
    inventory: list[dict[str, str]],
) -> None:
    prefix = site_id.lower()
    publish_artifact_set(
        directory,
        prefix,
        "test-revision",
        {
            f"{prefix}_findspot_polygon_mappings.json": json.dumps(records),
            f"{prefix}_polygon_inventory.json": json.dumps(inventory),
        },
    )


def _assur_inventory() -> list[dict[str, str]]:
    return [
        {"polygonId": polygon_id, "siteId": "ASSUR"} for polygon_id in ASSUR_POLYGONS
    ]


def _mapped_findspot(context: Context) -> Findspot:
    return Findspot(
        MAPPED_ID,
        site=context.provenance_service.find_by_id("ASSUR"),
        sector="S1",
        area="A1",
        building="",
        room="R1",
    )


@pytest.mark.parametrize("site_id", ["ASSUR", "KALHU", "NIPPUR", "URUK"])
def test_preview_matches_published_site_artifacts(
    context: Context, site_id: str
) -> None:
    prefix = site_id.lower()
    mapping = json.loads(
        read_validated_artifact(
            MAP_DATA_DIR, prefix, f"{prefix}_findspot_polygon_mappings.json"
        )
    )[0]
    findspot_id = mapping["findspotId"]
    site = context.provenance_service.find_by_id(site_id)
    assert site is not None
    context.findspot_repository.create(Findspot(findspot_id, site=site))

    result = _location(_client(context, MAP_DATA_DIR), findspot_id)

    assert result.status == falcon.HTTP_OK
    assert result.json == {
        **mapping,
        "siteId": site_id,
        "siteName": MapArtifactRepository.site_name(site_id),
        "sector": None,
        "area": None,
        "building": None,
        "room": None,
    }


def test_preview_preserves_all_areas_and_reads_only_one_findspot(
    tmp_path: Path, context: Context, monkeypatch: pytest.MonkeyPatch
) -> None:
    mapping = mapping_record(MAPPED_ID, *ASSUR_POLYGONS)
    _publish(tmp_path, "ASSUR", [mapping], _assur_inventory())
    context.findspot_repository.create(_mapped_findspot(context))
    find_by_ids = Mock(wraps=context.findspot_repository.find_by_ids)
    find_all = Mock(side_effect=AssertionError("unexpected full findspot read"))
    count_fragments = Mock(side_effect=AssertionError("unexpected fragment count"))
    monkeypatch.setattr(context.findspot_repository, "find_by_ids", find_by_ids)
    monkeypatch.setattr(context.findspot_repository, "find_all", find_all)
    monkeypatch.setattr(
        context.fragment_repository, "count_fragments_by_findspot_ids", count_fragments
    )

    result = _location(_client(context, tmp_path), MAPPED_ID)

    assert result.status == falcon.HTTP_OK
    assert result.json == {
        **mapping,
        "siteId": "ASSUR",
        "siteName": "Aššur",
        "sector": "S1",
        "area": "A1",
        "building": None,
        "room": "R1",
    }
    find_by_ids.assert_called_once_with((MAPPED_ID,))
    find_all.assert_not_called()
    count_fragments.assert_not_called()


@pytest.mark.parametrize(
    "invalid_id", ["abc", "-1", "1.5", "+1", "%D9%A1", "9007199254740992", "1" * 65]
)
def test_preview_rejects_invalid_id_before_querying_findspots(
    invalid_id: str, context: Context, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    find_by_ids = Mock(side_effect=AssertionError("unexpected findspot read"))
    monkeypatch.setattr(context.findspot_repository, "find_by_ids", find_by_ids)

    assert (
        _location(_client(context, tmp_path), invalid_id).status
        == falcon.HTTP_BAD_REQUEST
    )
    find_by_ids.assert_not_called()


@pytest.mark.parametrize(
    "findspot_id,site_id",
    [
        (0, "ASSUR"),
        (MAPPED_ID, "NIPPUR"),
        (103, "NINEVEH"),
        (104, None),
        (105, "ASSUR"),
    ],
    ids=["unmapped", "site-drift", "unsupported-site", "no-site", "unknown-id"],
)
def test_preview_omits_findspots_without_a_validated_mapping(
    findspot_id: int, site_id: str | None, tmp_path: Path, context: Context
) -> None:
    mapping = mapping_record(MAPPED_ID, *ASSUR_POLYGONS)
    _publish(tmp_path, "ASSUR", [mapping], _assur_inventory())
    _publish(tmp_path, "NIPPUR", [], [])
    if findspot_id != 105:
        site = context.provenance_service.find_by_id(site_id) if site_id else None
        # A stored location cannot override the published artifacts.
        stored_location = cast(
            MapLocation,
            MapLocationSchema().load(
                {key: value for key, value in mapping.items() if key != "findspotId"}
            ),
        )
        context.findspot_repository.create(
            Findspot(findspot_id, site=site, map_location=stored_location)
        )

    assert (
        _location(_client(context, tmp_path), findspot_id).status
        == falcon.HTTP_NOT_FOUND
    )


def test_preview_preserves_authorization_and_existing_map_data(
    tmp_path: Path, context: Context
) -> None:
    findspot = _mapped_findspot(context)
    mapping = mapping_record(MAPPED_ID, *ASSUR_POLYGONS)
    _publish(tmp_path, "ASSUR", [mapping], _assur_inventory())
    context.findspot_repository.create(findspot)
    seed_map_fragment(context.fragment_repository, findspot.site, MAPPED_ID, "X.100")
    seed_map_fragment(
        context.fragment_repository,
        findspot.site,
        MAPPED_ID,
        "X.101",
        scopes=[Scope.READ_CAIC_FRAGMENTS],
    )
    authorized = _client(context, tmp_path)
    guest = _client(attr.evolve(context, auth_backend=NoneAuthBackend(Guest)), tmp_path)

    guest_tablet = cast(testing.Result, guest.simulate_get("/fragments/X.100"))
    assert guest_tablet.status == falcon.HTTP_OK
    archaeology = _json_object(guest_tablet)["archaeology"]
    assert archaeology["siteId"] == "ASSUR"
    assert archaeology["findspotId"] == MAPPED_ID
    assert archaeology["findspot"]["siteId"] == "ASSUR"
    assert "mapLocation" not in archaeology["findspot"]
    assert guest.simulate_get("/fragments/X.101").status == falcon.HTTP_FORBIDDEN
    assert authorized.simulate_get("/fragments/X.101").status == falcon.HTTP_OK

    guest_location = _location(guest, MAPPED_ID)
    authorized_location = _location(authorized, MAPPED_ID)
    assert guest_location.status == authorized_location.status == falcon.HTTP_OK
    assert guest_location.json == authorized_location.json

    for client, count in [(guest, 1), (authorized, 2)]:
        map_data = cast(
            testing.Result, client.simulate_get("/findspots/map-data?site=ASSUR")
        )
        assert map_data.status == falcon.HTTP_OK
        assert map_data.json == {
            "findspots": [
                {
                    **{
                        key: value
                        for key, value in _json_object(guest_location).items()
                        if key not in {"source", "sourceRevision"}
                    },
                    "accessibleFragmentCount": count,
                }
            ]
        }


def test_fragment_dto_reports_tablet_site_separately_from_findspot_site(
    tmp_path: Path, context: Context
) -> None:
    _publish(
        tmp_path,
        "ASSUR",
        [mapping_record(MAPPED_ID, *ASSUR_POLYGONS)],
        _assur_inventory(),
    )
    context.findspot_repository.create(_mapped_findspot(context))
    site = context.provenance_service.find_by_id("NIPPUR")
    seed_map_fragment(context.fragment_repository, site, MAPPED_ID, "X.100")
    client = _client(context, tmp_path)

    tablet = cast(testing.Result, client.simulate_get("/fragments/X.100"))
    location = _location(client, MAPPED_ID)

    assert tablet.status == location.status == falcon.HTTP_OK
    archaeology = _json_object(tablet)["archaeology"]
    location_payload = _json_object(location)
    assert archaeology["siteId"] == "NIPPUR"
    assert archaeology["findspotId"] == location_payload["findspotId"]
    assert archaeology["findspot"]["siteId"] == "ASSUR"
    assert location_payload["siteId"] == "ASSUR"


@pytest.mark.parametrize(
    "problem",
    [
        "missing-manifest",
        "missing-inventory",
        "digest-mismatch",
        "invalid-mapping",
        "unknown-polygon",
        "wrong-inventory-site",
    ],
)
def test_preview_reports_artifact_failures_as_server_errors(
    problem: str, tmp_path: Path, context: Context
) -> None:
    records = [mapping_record(MAPPED_ID, *ASSUR_POLYGONS)]
    inventory = _assur_inventory()
    if problem == "missing-inventory":
        write_mappings(tmp_path, "ASSUR", records)
    elif problem != "missing-manifest":
        if problem == "unknown-polygon":
            inventory.pop()
        if problem == "wrong-inventory-site":
            inventory[0]["siteId"] = "NIPPUR"
        if problem == "invalid-mapping":
            records[0]["polygonIds"] = []
        _publish(tmp_path, "ASSUR", records, inventory)
        if problem == "digest-mismatch":
            (tmp_path / "assur_polygon_inventory.json").write_text(
                "[]", encoding="utf-8"
            )
    context.findspot_repository.create(_mapped_findspot(context))

    result = _location(_client(context, tmp_path), MAPPED_ID)

    assert result.status == falcon.HTTP_INTERNAL_SERVER_ERROR
    assert result.json == {"title": "500 Internal Server Error"}


def test_preview_reuses_the_validated_artifact_between_requests(
    tmp_path: Path, context: Context, monkeypatch: pytest.MonkeyPatch
) -> None:
    _publish(
        tmp_path,
        "ASSUR",
        [mapping_record(MAPPED_ID, *ASSUR_POLYGONS)],
        _assur_inventory(),
    )
    context.findspot_repository.create(_mapped_findspot(context))
    read_artifacts = Mock(wraps=map_artifact_repository.read_validated_artifacts)
    monkeypatch.setattr(
        map_artifact_repository, "read_validated_artifacts", read_artifacts
    )
    client = _client(context, tmp_path)

    first = _location(client, MAPPED_ID)
    second = _location(client, MAPPED_ID)

    assert first.status == second.status == falcon.HTTP_OK
    assert first.json == second.json
    read_artifacts.assert_called_once()
