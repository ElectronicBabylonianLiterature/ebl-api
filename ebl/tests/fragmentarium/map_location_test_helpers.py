import json
from pathlib import Path
from typing import cast

import attr
from falcon import testing

import ebl.app
from ebl.context import Context
from ebl.fragmentarium.application.map_artifact_repository import MapArtifactRepository
from ebl.fragmentarium.application.map_artifact_storage import publish_artifact_set
from ebl.fragmentarium.domain.findspot import Findspot
from scripts.maps.map_curated_mappings import CuratedMappingRecord


ASSUR_POLYGON_FIXTURES = (
    ("assur-bb6i-3d76dc1e02af", "bB6I"),
    ("assur-bc5ii-310134341079", "bC5II"),
)
ASSUR_POLYGONS = (ASSUR_POLYGON_FIXTURES[0][0], ASSUR_POLYGON_FIXTURES[1][0])
MAPPED_ID = 100


def preview_client(context: Context, directory: Path) -> testing.TestClient:
    return testing.TestClient(
        ebl.app.create_app(
            attr.evolve(
                context, map_artifact_repository=MapArtifactRepository(directory)
            )
        )
    )


def preview_location(client: testing.TestClient, findspot_id: object) -> testing.Result:
    return cast(
        testing.Result,
        client.simulate_get(f"/findspots/{findspot_id}/map-location"),
    )


def json_object(result: testing.Result) -> dict:
    payload = result.json
    assert isinstance(payload, dict)
    return payload


def publish_preview_artifacts(
    directory: Path,
    site_id: str,
    records: list[CuratedMappingRecord],
    inventory: list[dict[str, str]] | dict[str, str],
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


def assur_inventory() -> list[dict[str, str]]:
    return [
        {
            "polygonId": polygon_id,
            "name": name,
            "areaName": name,
            "siteId": "ASSUR",
            "siteName": "Aššur",
            "geometryChecksum": polygon_id.rsplit("-", 1)[-1],
        }
        for polygon_id, name in ASSUR_POLYGON_FIXTURES
    ]


def mapped_findspot(context: Context) -> Findspot:
    return Findspot(
        MAPPED_ID,
        site=context.provenance_service.find_by_id("ASSUR"),
        sector="S1",
        area="A1",
        building="",
        room="R1",
    )
