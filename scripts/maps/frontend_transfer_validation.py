from __future__ import annotations

from typing import Mapping, cast
from marshmallow import ValidationError

from scripts.maps.map_artifact_types import CurationRecord
from scripts.maps.map_curated_mappings import (
    CuratedMappingRecord,
    PendingCuratedCrosswalkRow,
)
from ebl.fragmentarium.application.map_json import load_strict_json
from ebl.fragmentarium.application.map_location_schema import MapLocationSchema
from ebl.fragmentarium.application.map_polygon_inventory import validated_polygon_ids
from scripts.maps.map_site_config import CRS_EPSG, SITE_CONFIGS

MAPPING_LOCATION_KEYS = (
    "polygonIds",
    "locationPrecision",
    "matchMethod",
    "source",
    "sourceRevision",
)
CURATION_TEMPLATE_VALUES = {
    "status": "needs-human-curation",
    "polygonIds": [],
    "matchMethod": "curated",
    "source": "human curation",
    "reviewer": "",
    "reviewDate": "",
}
CURATION_TEXT_KEYS = ("area", "sector", "building", "map")
MAX_JSON_SAFE_INTEGER = 2**53 - 1
RECORD_KEYS = {
    "mapping": frozenset(CuratedMappingRecord.__annotations__),
    "curation": frozenset(CurationRecord.__annotations__),
}


def _json_array(contents: dict[str, bytes], name: str) -> list[object]:
    payload = load_strict_json(contents[name].decode("utf-8"), name)
    if not isinstance(payload, list):
        raise ValueError(f"Expected a JSON array in {name}")
    return payload


def _typed_record(
    record: object, keys: frozenset[str], error: str
) -> dict[str, object]:
    if not isinstance(record, dict) or set(record) != keys:
        raise ValueError(error)
    return cast(dict[str, object], record)


def _is_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _differs(record: dict[str, object], expected: Mapping[str, object]) -> bool:
    return any(record.get(key) != value for key, value in expected.items())


def _is_polygon_id_list(value: object, polygon_ids: set[str]) -> bool:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        return False
    return len(value) == len(set(value)) and set(value) <= polygon_ids


def _findspot_identity(
    record: dict[str, object], kind: str, site_id: str, polygon_ids: set[str]
) -> int:
    findspot_id = record.get("findspotId")
    if (
        not isinstance(findspot_id, int)
        or isinstance(findspot_id, bool)
        or not _is_polygon_id_list(record.get("polygonIds"), polygon_ids)
    ):
        raise ValueError(f"Invalid {kind} identity for {site_id}")
    if not 0 <= findspot_id <= MAX_JSON_SAFE_INTEGER:
        raise ValueError(f"Invalid {kind} identity for {site_id}")
    return findspot_id


def _validate_mapping(record: dict[str, object], site_id: str) -> None:
    if not record["polygonIds"]:
        raise ValueError(f"Mapping has no polygons for {site_id}")
    MapLocationSchema().load({key: record.get(key) for key in MAPPING_LOCATION_KEYS})


def _validate_curation(
    record: dict[str, object], site_id: str, revision: str, polygon_ids: set[str]
) -> None:
    expected = {
        **CURATION_TEMPLATE_VALUES,
        "siteId": site_id,
        "siteName": SITE_CONFIGS[site_id].site_name,
        "sourceRevision": revision,
    }
    if (
        _differs(record, expected)
        or not _is_text(record.get("requiredDecision"))
        or not all(isinstance(record.get(key), str) for key in CURATION_TEXT_KEYS)
    ):
        raise ValueError(f"Invalid curation template for {site_id}")
    _validate_curation_context(record, site_id, polygon_ids)


def _validate_curation_context(
    record: dict[str, object], site_id: str, polygon_ids: set[str]
) -> None:
    error = f"Invalid curation context for {site_id}"
    source_rows = record.get("sourceRows")
    if record.get("derivationStatus") not in ("resolved", "unresolved", "conflict"):
        raise ValueError(error)
    if record.get("membershipStatus") not in ("confirmed", "unverified-or-conflicting"):
        raise ValueError(error)
    if not _is_polygon_id_list(record.get("candidatePolygonIds"), polygon_ids):
        raise ValueError(error)
    if not isinstance(source_rows, list) or not source_rows:
        raise ValueError(error)
    if any(
        not isinstance(row, dict) or type(row.get("findspotId")) is not int
        for row in source_rows
    ):
        raise ValueError(error)
    try:
        PendingCuratedCrosswalkRow().load(record)
    except ValidationError as exception:
        raise ValueError(error) from exception


def _validated_findspot_ids(
    records_by_kind: dict[str, list[object]],
    site_id: str,
    revision: str,
    polygon_ids: set[str],
) -> set[int]:
    findspot_ids: set[int] = set()
    for kind, records in records_by_kind.items():
        for item in records:
            error = f"Invalid {kind} record for {site_id}"
            record = _typed_record(item, RECORD_KEYS[kind], error)
            findspot_id = _findspot_identity(record, kind, site_id, polygon_ids)
            if findspot_id in findspot_ids:
                raise ValueError(f"Invalid {kind} identity for {site_id}")
            if kind == "mapping":
                _validate_mapping(record, site_id)
            else:
                _validate_curation(record, site_id, revision, polygon_ids)
            findspot_ids.add(findspot_id)
    return findspot_ids


def site_summary(
    contents: dict[str, bytes], revisions: dict[str, str], site_id: str
) -> tuple[dict[str, object], set[int]]:
    config = SITE_CONFIGS[site_id]
    prefix = site_id.lower()
    inventory = _json_array(contents, f"{prefix}_polygon_inventory.json")
    mappings = _json_array(contents, f"{prefix}_findspot_polygon_mappings.json")
    curation = _json_array(
        contents, f"{prefix}_findspot_polygon_curation_template.json"
    )
    polygon_ids = validated_polygon_ids(inventory, site_id)
    findspot_ids = _validated_findspot_ids(
        {"mapping": mappings, "curation": curation},
        site_id,
        revisions[site_id],
        polygon_ids,
    )
    distinct_polygons = {
        polygon_id
        for mapping in mappings
        if isinstance(mapping, dict)
        for polygon_id in mapping["polygonIds"]
    }
    return (
        {
            "siteId": site_id,
            "siteName": config.site_name,
            "authoritativeSource": config.source_label,
            "sourceCrs": CRS_EPSG[config.crs_kind],
            "sourceRevision": revisions[site_id],
            "polygonCount": len(inventory),
            "mappingCount": len(mappings),
            "distinctMappedPolygonCount": len(distinct_polygons),
            "pendingCurationCount": len(curation),
            "unresolvedCount": sum(
                isinstance(record, dict) and record["derivationStatus"] == "unresolved"
                for record in curation
            ),
            "conflictCount": sum(
                isinstance(record, dict) and record["derivationStatus"] == "conflict"
                for record in curation
            ),
        },
        findspot_ids,
    )
