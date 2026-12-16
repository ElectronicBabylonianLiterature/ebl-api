import json
from pathlib import Path
from unittest.mock import Mock

import falcon
import pytest

from ebl.context import Context
from ebl.fragmentarium.application import map_artifact_repository
from ebl.fragmentarium.application.map_artifact_repository import MapArtifactRepository
from ebl.fragmentarium.application.map_artifact_storage import (
    publish_artifact_set,
    read_validated_artifact,
)
from ebl.fragmentarium.application.map_paths import MAP_DATA_DIR
from ebl.fragmentarium.domain.findspot import Findspot
from ebl.tests.fragmentarium.map_data_test_helpers import mapping_record
from ebl.tests.fragmentarium.map_location_test_helpers import (
    ASSUR_POLYGONS,
    MAPPED_ID,
    assur_inventory,
    mapped_findspot,
    preview_client,
    preview_location,
    publish_preview_artifacts,
)


@pytest.mark.parametrize("site_id", ["ASSUR", "KALHU", "NIPPUR", "URUK", "EMAR"])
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

    result = preview_location(preview_client(context, MAP_DATA_DIR), findspot_id)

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


def test_preview_serializes_a_multi_polygon_emar_mapping(context: Context) -> None:
    mappings = json.loads(
        read_validated_artifact(
            MAP_DATA_DIR, "emar", "emar_findspot_polygon_mappings.json"
        )
    )
    mapping = next(record for record in mappings if record["findspotId"] == 5104)
    assert len(mapping["polygonIds"]) > 1
    site = context.provenance_service.find_by_id("EMAR")
    assert site is not None
    context.findspot_repository.create(Findspot(5104, site=site))

    result = preview_location(preview_client(context, MAP_DATA_DIR), 5104)

    assert result.status == falcon.HTTP_OK
    assert result.json == {
        **mapping,
        "siteId": "EMAR",
        "siteName": "Emar",
        "sector": None,
        "area": None,
        "building": None,
        "room": None,
    }


@pytest.mark.parametrize(
    "problem",
    [
        "missing-manifest",
        "invalid-manifest-version",
        "undeclared-inventory",
        "missing-declared-inventory",
        "digest-mismatch",
        "invalid-mapping",
        "non-array-inventory",
        "unknown-polygon",
        "wrong-inventory-site",
    ],
)
def test_preview_reports_artifact_failures_as_server_errors(
    problem: str, tmp_path: Path, context: Context
) -> None:
    records = [mapping_record(MAPPED_ID, *ASSUR_POLYGONS)]
    inventory = assur_inventory()
    if problem == "undeclared-inventory":
        publish_artifact_set(
            tmp_path,
            "assur",
            "test-revision",
            {"assur_findspot_polygon_mappings.json": json.dumps(records)},
        )
    elif problem != "missing-manifest":
        if problem == "unknown-polygon":
            inventory.pop()
        if problem == "wrong-inventory-site":
            inventory[0]["siteId"] = "NIPPUR"
        if problem == "invalid-mapping":
            records[0]["polygonIds"] = []
        publish_preview_artifacts(
            tmp_path,
            "ASSUR",
            records,
            {} if problem == "non-array-inventory" else inventory,
        )
        inventory_path = tmp_path / "assur_polygon_inventory.json"
        if problem == "missing-declared-inventory":
            inventory_path.unlink()
        if problem == "digest-mismatch":
            inventory_path.write_text("[]", encoding="utf-8")
        if problem == "invalid-manifest-version":
            manifest_path = tmp_path / "assur_artifact_manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["schemaVersion"] = 2
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    context.findspot_repository.create(mapped_findspot(context))

    client = preview_client(context, tmp_path)
    result = preview_location(client, MAPPED_ID)
    bulk = client.simulate_get("/findspots/map-data?site=ASSUR")

    assert result.status == falcon.HTTP_INTERNAL_SERVER_ERROR
    assert result.json == {"title": "500 Internal Server Error"}
    assert bulk.status == (
        falcon.HTTP_NOT_FOUND
        if problem == "missing-manifest"
        else falcon.HTTP_INTERNAL_SERVER_ERROR
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("name", None),
        ("geometryChecksum", None),
        ("geometryChecksum", "not-a-checksum"),
        ("geometryChecksum", "123456789abc"),
        ("name", "Another area"),
        ("areaName", "Another area"),
        ("siteName", "Another site"),
    ],
)
def test_preview_rejects_malformed_inventory_identity_with_valid_manifest(
    field: str, value: str | None, tmp_path: Path, context: Context
) -> None:
    inventory = assur_inventory()
    if value is None:
        inventory[0].pop(field)
    else:
        inventory[0][field] = value
    records = [mapping_record(MAPPED_ID, *ASSUR_POLYGONS)]
    publish_preview_artifacts(tmp_path, "ASSUR", records, inventory)
    context.findspot_repository.create(mapped_findspot(context))

    result = preview_location(preview_client(context, tmp_path), MAPPED_ID)

    assert result.status == falcon.HTTP_INTERNAL_SERVER_ERROR
    assert result.json == {"title": "500 Internal Server Error"}


def test_preview_reuses_the_validated_artifact_between_requests(
    tmp_path: Path, context: Context, monkeypatch: pytest.MonkeyPatch
) -> None:
    publish_preview_artifacts(
        tmp_path,
        "ASSUR",
        [mapping_record(MAPPED_ID, *ASSUR_POLYGONS)],
        assur_inventory(),
    )
    context.findspot_repository.create(mapped_findspot(context))
    read_artifacts = Mock(wraps=map_artifact_repository.read_validated_artifacts)
    monkeypatch.setattr(
        map_artifact_repository, "read_validated_artifacts", read_artifacts
    )
    client = preview_client(context, tmp_path)

    first = client.simulate_get("/findspots/map-data?site=ASSUR")
    second = preview_location(client, MAPPED_ID)

    assert first.status == second.status == falcon.HTTP_OK
    read_artifacts.assert_called_once()
