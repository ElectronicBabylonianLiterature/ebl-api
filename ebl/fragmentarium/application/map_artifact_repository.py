from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import Sequence, cast

from ebl.fragmentarium.application.map_artifact_storage import (
    artifact_manifest_name,
    read_validated_artifact,
    read_validated_artifacts,
)
from ebl.fragmentarium.application.map_location_schema import MapLocationSchema
from ebl.fragmentarium.application.map_json import is_bson_int64, load_strict_json
from ebl.fragmentarium.application.map_paths import MAP_DATA_DIR
from ebl.fragmentarium.application.map_site_config import SITE_NAMES
from ebl.fragmentarium.domain.map_location import MapLocation


@dataclass(frozen=True)
class SiteMapLocation:
    site_id: str
    location: MapLocation


class MapArtifactRepository:
    def __init__(self, data_dir: Path = MAP_DATA_DIR) -> None:
        self._data_dir = data_dir.resolve()
        self._site_locations: dict[str, dict[int, SiteMapLocation]] = {}
        self._inventory_checked_sites: set[str] = set()
        self._cache_lock = Lock()

    def known_site_ids(self) -> tuple[str, ...]:
        return tuple(
            site_id
            for site_id in SITE_NAMES
            if (self._data_dir / artifact_manifest_name(site_id.lower())).is_file()
        )

    @staticmethod
    def supports_site(site_id: str) -> bool:
        return site_id in SITE_NAMES

    @staticmethod
    def site_name(site_id: str) -> str:
        MapArtifactRepository._require_known_site(site_id)
        return SITE_NAMES[site_id]

    def load_site_map_locations(self, site_id: str) -> dict[int, SiteMapLocation]:
        self._require_known_site(site_id)
        with self._cache_lock:
            if site_id not in self._site_locations:
                filename = self._mappings_filename(site_id)
                raw = read_validated_artifact(self._data_dir, site_id.lower(), filename)
                self._site_locations[site_id] = self._parse_site_map_locations(
                    site_id, raw
                )
            return dict(self._site_locations[site_id])

    def find_site_map_location(
        self, site_id: str, findspot_id: int
    ) -> SiteMapLocation | None:
        self._require_known_site(site_id)
        with self._cache_lock:
            if site_id not in self._inventory_checked_sites:
                inventory_filename = f"{site_id.lower()}_polygon_inventory.json"
                raw_mappings, raw_inventory = read_validated_artifacts(
                    self._data_dir,
                    site_id.lower(),
                    (self._mappings_filename(site_id), inventory_filename),
                )
                locations = self._parse_site_map_locations(site_id, raw_mappings)
                self._validate_polygon_inventory(
                    site_id, locations, raw_inventory, inventory_filename
                )
                self._site_locations[site_id] = locations
                self._inventory_checked_sites.add(site_id)
            return self._site_locations[site_id].get(findspot_id)

    @classmethod
    def _parse_site_map_locations(
        cls, site_id: str, raw: str
    ) -> dict[int, SiteMapLocation]:
        entries = load_strict_json(raw, cls._mappings_filename(site_id))
        if not isinstance(entries, list):
            raise ValueError(f"Map mappings for {site_id} must be a JSON array.")

        locations: dict[int, SiteMapLocation] = {}
        schema = MapLocationSchema()
        for index, entry in enumerate(entries):
            findspot_id, location = cls._load_entry(schema, site_id, index, entry)
            if findspot_id in locations:
                raise ValueError(
                    f"Duplicate findspot ID {findspot_id} in {site_id} mappings."
                )
            locations[findspot_id] = SiteMapLocation(site_id, location)
        return locations

    @staticmethod
    def _validate_polygon_inventory(
        site_id: str,
        locations: dict[int, SiteMapLocation],
        raw: str,
        filename: str,
    ) -> None:
        inventory = load_strict_json(raw, filename)
        if not isinstance(inventory, list):
            raise ValueError(f"Polygon inventory for {site_id} must be a JSON array.")
        polygon_ids: set[str] = set()
        for record in inventory:
            if not isinstance(record, dict) or record.get("siteId") != site_id:
                raise ValueError(
                    f"Polygon inventory entry has the wrong site for {site_id}."
                )
            polygon_id = record.get("polygonId")
            if (
                not isinstance(polygon_id, str)
                or not polygon_id.strip()
                or polygon_id in polygon_ids
            ):
                raise ValueError(f"Invalid polygon identity in {site_id} inventory.")
            polygon_ids.add(polygon_id)
        for findspot_id, row in locations.items():
            if not polygon_ids.issuperset(row.location.polygon_ids):
                raise ValueError(
                    f"Mapping for findspot {findspot_id} references polygons outside "
                    f"the {site_id} inventory."
                )

    def load_map_locations(
        self, site_ids: Sequence[str] | None = None
    ) -> dict[int, SiteMapLocation]:
        target_ids = tuple(site_ids) if site_ids is not None else self.known_site_ids()
        locations: dict[int, SiteMapLocation] = {}
        for site_id in target_ids:
            for findspot_id, site_location in self.load_site_map_locations(
                site_id
            ).items():
                existing = locations.get(findspot_id)
                if existing is not None:
                    raise ValueError(
                        f"Duplicate findspot ID {findspot_id} across sites "
                        f"{existing.site_id} and {site_id}."
                    )
                locations[findspot_id] = site_location
        return locations

    @staticmethod
    def _load_entry(
        schema: MapLocationSchema, site_id: str, index: int, entry: object
    ) -> tuple[int, MapLocation]:
        if not isinstance(entry, dict):
            raise ValueError(
                f"Map mapping {index} for {site_id} must be a JSON object."
            )
        if "findspotId" not in entry:
            raise ValueError(f"Map mapping {index} for {site_id} has no findspotId.")
        findspot_id = entry["findspotId"]
        if not is_bson_int64(findspot_id):
            raise ValueError(
                f"Map mapping {index} for {site_id} has an invalid findspotId."
            )
        payload = {key: value for key, value in entry.items() if key != "findspotId"}
        return findspot_id, cast(MapLocation, schema.load(payload))

    @staticmethod
    def _require_known_site(site_id: str) -> None:
        if site_id not in SITE_NAMES:
            raise ValueError(f"Unknown map site ID: {site_id!r}.")

    @staticmethod
    def _mappings_filename(site_id: str) -> str:
        return f"{site_id.lower()}_findspot_polygon_mappings.json"
