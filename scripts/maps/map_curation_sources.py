"""Which reviewed curation files feed a site's generated artifacts.

A site may commit a default curation file (``MapSiteConfig.curated_path``).
A curator who completes rows of a generated curation template passes that
file explicitly. The mode decides how the two combine:

* ``supplement`` (default): the site's default curation plus the explicit
  file. Rows of the explicit file override default rows for the same
  findspot; unchanged pending template rows add nothing.
* ``replace``: only the explicit file, ignoring the site default.
* ``none``: no curated rows at all (a reset; every curated findspot returns
  to the curation template).
"""

from __future__ import annotations

from enum import Enum
from pathlib import Path
from typing import AbstractSet

from scripts.maps.map_curated_mappings import (
    CuratedMappingRecord,
    load_curated_mappings,
)
from scripts.maps.map_site_config import MapSiteConfig


class CurationMode(str, Enum):
    SUPPLEMENT = "supplement"
    REPLACE = "replace"
    NONE = "none"


def load_site_curation(
    config: MapSiteConfig,
    explicit_path: Path | None,
    mode: CurationMode,
    known_polygon_ids: set[str],
    authoritative_findspot_ids: AbstractSet[int],
) -> tuple[CuratedMappingRecord, ...]:
    if mode is CurationMode.NONE:
        if explicit_path is not None:
            raise ValueError("A curation file cannot be combined with mode 'none'.")
        return ()
    if mode is CurationMode.REPLACE and explicit_path is None:
        raise ValueError("Curation mode 'replace' needs a curation file.")

    def load(path: Path | None) -> tuple[CuratedMappingRecord, ...]:
        return load_curated_mappings(
            path, config.site_id, known_polygon_ids, authoritative_findspot_ids
        )

    explicit = load(explicit_path)
    if mode is CurationMode.REPLACE or _same_file(explicit_path, config.curated_path):
        return explicit
    overridden = {record["findspotId"] for record in explicit}
    defaults = tuple(
        record
        for record in load(config.curated_path)
        if record["findspotId"] not in overridden
    )
    return defaults + explicit


def _same_file(first: Path | None, second: Path | None) -> bool:
    if first is None or second is None:
        return False
    if first.exists() and second.exists():
        return first.samefile(second)
    return first.resolve() == second.resolve()
