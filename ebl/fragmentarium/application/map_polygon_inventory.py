import re
from typing import TypedDict, cast

from ebl.fragmentarium.application.map_polygon_identity import (
    contains_control_character,
    polygon_id_from_checksum,
    polygon_match_key,
)
from ebl.fragmentarium.application.map_site_config import SITE_NAMES


class InventoryRecord(TypedDict):
    polygonId: str
    name: str
    areaName: str
    siteId: str
    siteName: str
    geometryChecksum: str


INVENTORY_KEYS = frozenset(InventoryRecord.__annotations__)


def _inventory_identity(record: dict[str, object], site_id: str) -> tuple[str, str]:
    error = f"Invalid inventory identity for {site_id}"
    name = record.get("name")
    checksum = record.get("geometryChecksum")
    if (
        not isinstance(name, str)
        or not name.strip()
        or contains_control_character(name)
    ):
        raise ValueError(error)
    if not isinstance(checksum, str) or not re.fullmatch(r"[0-9a-f]{12}", checksum):
        raise ValueError(error)
    polygon_id = polygon_id_from_checksum(site_id.lower(), name, checksum)
    area_name = polygon_match_key(name)
    expected = {
        "polygonId": polygon_id,
        "areaName": area_name,
        "siteId": site_id,
        "siteName": SITE_NAMES[site_id],
    }
    if not area_name.strip() or any(
        record.get(key) != value for key, value in expected.items()
    ):
        raise ValueError(error)
    return polygon_id, checksum


def validated_polygon_ids(inventory: list[object], site_id: str) -> set[str]:
    polygon_ids: set[str] = set()
    checksums: set[str] = set()
    for item in inventory:
        if not isinstance(item, dict) or set(item) != INVENTORY_KEYS:
            raise ValueError(f"Invalid inventory record for {site_id}")
        polygon_id, checksum = _inventory_identity(
            cast(dict[str, object], item), site_id
        )
        if polygon_id in polygon_ids or checksum in checksums:
            raise ValueError(f"Invalid inventory identity for {site_id}")
        polygon_ids.add(polygon_id)
        checksums.add(checksum)
    return polygon_ids
