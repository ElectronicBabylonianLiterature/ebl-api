from pathlib import Path
from typing import cast
from unittest.mock import Mock

import attr
import falcon
import pytest
from falcon import testing
from falcon_auth import NoneAuthBackend

from ebl.common.domain.scopes import Scope
from ebl.context import Context
from ebl.fragmentarium.application.map_location_schema import MapLocationSchema
from ebl.fragmentarium.domain.findspot import Findspot
from ebl.fragmentarium.domain.map_location import MapLocation
from ebl.tests.fragmentarium.map_data_test_helpers import (
    mapping_record,
    seed_map_fragment,
)
from ebl.tests.fragmentarium.map_location_test_helpers import (
    ASSUR_POLYGONS,
    MAPPED_ID,
    assur_inventory,
    json_object,
    mapped_findspot,
    preview_client,
    preview_location,
    publish_preview_artifacts,
)
from ebl.users.domain.user import Guest


def test_preview_preserves_all_areas_and_reads_only_one_findspot(
    tmp_path: Path, context: Context, monkeypatch: pytest.MonkeyPatch
) -> None:
    mapping = mapping_record(MAPPED_ID, *ASSUR_POLYGONS)
    publish_preview_artifacts(tmp_path, "ASSUR", [mapping], assur_inventory())
    context.findspot_repository.create(mapped_findspot(context))
    find_by_ids = Mock(wraps=context.findspot_repository.find_by_ids)
    find_all = Mock(side_effect=AssertionError("unexpected full findspot read"))
    count_fragments = Mock(side_effect=AssertionError("unexpected fragment count"))
    monkeypatch.setattr(context.findspot_repository, "find_by_ids", find_by_ids)
    monkeypatch.setattr(context.findspot_repository, "find_all", find_all)
    monkeypatch.setattr(
        context.fragment_repository, "count_fragments_by_findspot_ids", count_fragments
    )

    result = preview_location(preview_client(context, tmp_path), MAPPED_ID)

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
        preview_location(preview_client(context, tmp_path), invalid_id).status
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
    publish_preview_artifacts(tmp_path, "ASSUR", [mapping], assur_inventory())
    publish_preview_artifacts(tmp_path, "NIPPUR", [], [])
    if findspot_id != 105:
        site = context.provenance_service.find_by_id(site_id) if site_id else None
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
        preview_location(preview_client(context, tmp_path), findspot_id).status
        == falcon.HTTP_NOT_FOUND
    )


def test_preview_preserves_authorization_and_existing_map_data(
    tmp_path: Path, context: Context
) -> None:
    findspot = mapped_findspot(context)
    restricted_only_id = MAPPED_ID + 1
    mappings = [
        mapping_record(MAPPED_ID, *ASSUR_POLYGONS),
        mapping_record(restricted_only_id, ASSUR_POLYGONS[1]),
    ]
    publish_preview_artifacts(tmp_path, "ASSUR", mappings, assur_inventory())
    context.findspot_repository.create(findspot)
    context.findspot_repository.create(attr.evolve(findspot, id_=restricted_only_id))
    seed_map_fragment(context.fragment_repository, findspot.site, MAPPED_ID, "X.100")
    for findspot_id, number in [(MAPPED_ID, "X.101"), (restricted_only_id, "X.102")]:
        seed_map_fragment(
            context.fragment_repository,
            findspot.site,
            findspot_id,
            number,
            scopes=[Scope.READ_CAIC_FRAGMENTS],
        )
    authorized = preview_client(context, tmp_path)
    guest = preview_client(
        attr.evolve(context, auth_backend=NoneAuthBackend(Guest)), tmp_path
    )

    guest_tablet = cast(testing.Result, guest.simulate_get("/fragments/X.100"))
    assert guest_tablet.status == falcon.HTTP_OK
    archaeology = json_object(guest_tablet)["archaeology"]
    assert archaeology["siteId"] == "ASSUR"
    assert archaeology["findspotId"] == MAPPED_ID
    assert archaeology["findspot"]["siteId"] == "ASSUR"
    assert "mapLocation" not in archaeology["findspot"]
    for number in ("X.101", "X.102"):
        assert (
            guest.simulate_get(f"/fragments/{number}").status == falcon.HTTP_FORBIDDEN
        )
        assert authorized.simulate_get(f"/fragments/{number}").status == falcon.HTTP_OK

    public_locations = []
    for findspot_id in (MAPPED_ID, restricted_only_id):
        guest_location = preview_location(guest, findspot_id)
        authorized_location = preview_location(authorized, findspot_id)
        assert guest_location.status == authorized_location.status == falcon.HTTP_OK
        assert guest_location.json == authorized_location.json
        public_locations.append(json_object(guest_location))

    for client, counts in [(guest, (1, 0)), (authorized, (2, 1))]:
        map_data = cast(
            testing.Result, client.simulate_get("/findspots/map-data?site=ASSUR")
        )
        assert map_data.status == falcon.HTTP_OK
        assert map_data.json == {
            "findspots": [
                {
                    **{
                        key: value
                        for key, value in location.items()
                        if key not in {"source", "sourceRevision"}
                    },
                    "accessibleFragmentCount": counts[index],
                }
                for index, location in enumerate(public_locations)
            ]
        }


def test_fragment_dto_reports_tablet_site_separately_from_findspot_site(
    tmp_path: Path, context: Context
) -> None:
    publish_preview_artifacts(
        tmp_path,
        "ASSUR",
        [mapping_record(MAPPED_ID, *ASSUR_POLYGONS)],
        assur_inventory(),
    )
    context.findspot_repository.create(mapped_findspot(context))
    site = context.provenance_service.find_by_id("NIPPUR")
    seed_map_fragment(context.fragment_repository, site, MAPPED_ID, "X.100")
    client = preview_client(context, tmp_path)

    tablet = cast(testing.Result, client.simulate_get("/fragments/X.100"))
    location = preview_location(client, MAPPED_ID)

    assert tablet.status == location.status == falcon.HTTP_OK
    archaeology = json_object(tablet)["archaeology"]
    location_payload = json_object(location)
    assert archaeology["siteId"] == "NIPPUR"
    assert archaeology["findspotId"] == location_payload["findspotId"]
    assert archaeology["findspot"]["siteId"] == "ASSUR"
    assert location_payload["siteId"] == "ASSUR"
