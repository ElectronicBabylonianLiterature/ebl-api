from typing import Sequence
from ebl.common.domain.scopes import Scope
from ebl.fragmentarium.application.fragment_repository import FragmentRepository
from ebl.provenance.domain.provenance_model import ProvenanceRecord
from ebl.fragmentarium.domain.archaeology import Archaeology
from ebl.tests.factories.fragment import FragmentFactory
from ebl.transliteration.domain.museum_number import MuseumNumber
from pathlib import Path
import json
from ebl.fragmentarium.application.map_artifact_storage import publish_artifact_set
from ebl.fragmentarium.application.map_site_config import SITE_NAMES
from scripts.maps.map_curated_mappings import CuratedMappingRecord


def mapping_record(findspot_id: int, *polygon_ids: str) -> CuratedMappingRecord:
    return {
        "findspotId": findspot_id,
        "polygonIds": list(polygon_ids),
        "locationPrecision": "excavation-area",
        "matchMethod": "verified-source",
        "source": "Test Tafeln.ods",
        "sourceRevision": "2026-08-05",
    }


def write_mappings(
    data_dir: Path, site_id: str, records: list[CuratedMappingRecord]
) -> None:
    prefix = site_id.lower()
    polygon_ids = sorted(
        {polygon_id for record in records for polygon_id in record["polygonIds"]}
    )
    inventory = [
        {
            "polygonId": polygon_id,
            "name": polygon_id[len(prefix) + 1 :].rsplit("-", 1)[0],
            "areaName": polygon_id[len(prefix) + 1 :].rsplit("-", 1)[0],
            "siteId": site_id,
            "siteName": SITE_NAMES[site_id],
            "geometryChecksum": polygon_id.rsplit("-", 1)[-1],
        }
        for polygon_id in polygon_ids
    ]
    publish_artifact_set(
        data_dir,
        prefix,
        "test-revision",
        {
            f"{prefix}_findspot_polygon_mappings.json": json.dumps(records),
            f"{prefix}_polygon_inventory.json": json.dumps(inventory),
        },
    )


def seed_map_fragment(
    fragment_repository: FragmentRepository,
    site: ProvenanceRecord | None,
    findspot_id: int,
    number: str,
    scopes: Sequence[Scope] = (),
) -> None:
    fragment = FragmentFactory.build(
        number=MuseumNumber.of(number),
        archaeology=Archaeology(site=site, findspot_id=findspot_id),
        authorized_scopes=list(scopes),
    )
    fragment_repository.create(fragment)
