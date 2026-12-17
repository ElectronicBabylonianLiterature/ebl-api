"""Which reviewed curation files feed a site's generated artifacts.

A site may commit a default curation file (``MapSiteConfig.curated_path``).
A curator who completes rows of a generated curation template passes that
file explicitly. The mode decides how the two combine:

* ``supplement`` (default): the site's default curation plus the explicit
  file. Unchanged pending template rows add nothing. An explicit row for a
  findspot the default already curates must repeat that assignment; a
  different assignment is rejected.
* ``override``: like ``supplement``, but explicit rows replace the default
  assignment of the same findspot. Use it to correct a reviewed mapping.
* ``replace``: only the explicit file, ignoring the site default.
* ``none``: no curated rows at all (a reset; every curated findspot returns
  to the curation template).

The generator is stateless: each run combines the committed default with the
one explicit file it is given. Supplemental files must therefore be
cumulative. When a later template is completed, merge it with every earlier
supplemental file that is not yet committed, one row per findspotId: a
completed decision replaces the earlier pending row of the same findspot
(the loader rejects duplicate findspotIds). Alternatively commit the earlier
decisions to the site default first.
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
    OVERRIDE = "override"
    REPLACE = "replace"
    NONE = "none"


def load_site_curation(
    config: MapSiteConfig,
    explicit_path: Path | None,
    mode: CurationMode | str,
    known_polygon_ids: set[str],
    authoritative_findspot_ids: AbstractSet[int],
) -> tuple[CuratedMappingRecord, ...]:
    mode = curation_mode(mode)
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
    defaults = load(config.curated_path)
    if mode is CurationMode.SUPPLEMENT:
        _reject_conflicts(defaults, explicit)
        committed = {record["findspotId"] for record in defaults}
        explicit = tuple(
            record for record in explicit if record["findspotId"] not in committed
        )
    overridden = {record["findspotId"] for record in explicit}
    return (
        tuple(record for record in defaults if record["findspotId"] not in overridden)
        + explicit
    )


def curation_mode(mode: object) -> CurationMode:
    """Accept a CurationMode or its exact value; reject anything else."""
    if isinstance(mode, CurationMode):
        return mode
    if isinstance(mode, str):
        try:
            return CurationMode(mode)
        except ValueError:
            pass
    choices = ", ".join(repr(choice.value) for choice in CurationMode)
    raise ValueError(f"Unknown curation mode {mode!r}; expected one of {choices}.")


def curation_inputs(
    config: MapSiteConfig, explicit_path: Path | None, mode: CurationMode | str
) -> tuple[Path, ...]:
    """Every file a run reads curated rows from, for aliasing checks."""
    mode = curation_mode(mode)
    if mode is CurationMode.NONE:
        return ()
    if mode is CurationMode.REPLACE:
        return tuple(path for path in (explicit_path,) if path is not None)
    return tuple(
        path for path in (config.curated_path, explicit_path) if path is not None
    )


def _assignment(record: CuratedMappingRecord) -> tuple[object, ...]:
    return (sorted(record["polygonIds"]), record["locationPrecision"])


def _reject_conflicts(
    defaults: tuple[CuratedMappingRecord, ...],
    explicit: tuple[CuratedMappingRecord, ...],
) -> None:
    committed = {record["findspotId"]: record for record in defaults}
    conflicts = sorted(
        record["findspotId"]
        for record in explicit
        if record["findspotId"] in committed
        and _assignment(record) != _assignment(committed[record["findspotId"]])
    )
    if conflicts:
        raise ValueError(
            "Curated rows conflict with the committed curation for findspots "
            f"{', '.join(map(str, conflicts))}. Use curation mode 'override' "
            "to replace reviewed assignments."
        )


def _same_file(first: Path | None, second: Path | None) -> bool:
    if first is None or second is None:
        return False
    if first.exists() and second.exists():
        return first.samefile(second)
    return first.resolve() == second.resolve()
