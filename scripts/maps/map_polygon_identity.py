from __future__ import annotations

import re
import unicodedata

from ebl.fragmentarium.application.map_polygon_identity import (
    contains_control_character,
    polygon_id_from_checksum,
    polygon_match_key,
    slugify,
)
from scripts.maps.map_geometry import (
    MultiPolygon,
    canonical_geometry_checksum,
)

__all__ = [
    "build_polygon_id",
    "contains_control_character",
    "normalize_label",
    "polygon_match_key",
    "slugify",
]


def build_polygon_id(
    prefix: str, name: str, canonical_geometry: MultiPolygon
) -> tuple[str, str]:
    if contains_control_character(name):
        raise ValueError(f"Polygon name contains a control character: {name!r}")
    checksum = canonical_geometry_checksum(canonical_geometry)
    return polygon_id_from_checksum(prefix, name, checksum), checksum


def normalize_label(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).strip()
    return re.sub(r"\s+", " ", normalized).casefold()
