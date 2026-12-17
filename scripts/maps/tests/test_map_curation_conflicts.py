import dataclasses
import json
import shutil
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from typing import cast

import pytest

from scripts.maps.map_artifact_cli import main
from scripts.maps.map_artifact_generator import (
    build_site_artifacts,
    write_site_artifacts,
)
from scripts.maps.map_artifact_types import SiteArtifacts
from scripts.maps.map_curation_sources import CurationMode
from scripts.maps.map_artifact_generator import DEFAULT_OUTPUT_DIR as MAP_DATA_DIR
from scripts.maps.map_site_config import SITE_CONFIGS

EMAR = SITE_CONFIGS["EMAR"]
REVISION = "2026-12-16"
REVIEW = {"reviewer": "Farhan", "reviewDate": "2026-12-16"}


@pytest.fixture(scope="module")
def default() -> SiteArtifacts:
    return build_site_artifacts(EMAR, REVISION)


def committed_row(findspot_id: int) -> dict[str, object]:
    rows = json.loads(Path(str(EMAR.curated_path)).read_text(encoding="utf-8"))
    return next(row for row in rows if row["findspotId"] == findspot_id)


def write_rows(path: Path, rows: list[dict[str, object]]) -> Path:
    path.write_text(json.dumps(rows), encoding="utf-8")
    return path


def completed(
    artifacts: SiteArtifacts, findspot_id: int, polygon: str
) -> dict[str, object]:
    row = next(r for r in artifacts["curation"] if r["findspotId"] == findspot_id)
    return {**json.loads(json.dumps(row)), "polygonIds": [polygon], **REVIEW}


def mapped_ids(artifacts: SiteArtifacts) -> set[int]:
    return {record["findspotId"] for record in artifacts["mappings"]}


def test_supplement_rejects_a_different_assignment(
    tmp_path: Path, default: SiteArtifacts
) -> None:
    polygon = default["inventory"][0]["polygonId"]
    path = write_rows(
        tmp_path / "conflict.json", [{**committed_row(5104), "polygonIds": [polygon]}]
    )
    with pytest.raises(ValueError, match="findspots 5104.*'override'"):
        build_site_artifacts(EMAR, REVISION, path)


def test_supplement_accepts_a_repeated_assignment(
    tmp_path: Path, default: SiteArtifacts
) -> None:
    row = committed_row(5104)
    polygons = [str(polygon) for polygon in cast(list[object], row["polygonIds"])]
    path = write_rows(tmp_path / "same.json", [{**row, "polygonIds": polygons[::-1]}])
    assert build_site_artifacts(EMAR, REVISION, path) == default


def test_override_replaces_the_reviewed_assignment(
    tmp_path: Path, default: SiteArtifacts
) -> None:
    polygon = default["inventory"][0]["polygonId"]
    path = write_rows(
        tmp_path / "override.json",
        [{**committed_row(5104), "polygonIds": [polygon]}],
    )
    artifacts = build_site_artifacts(
        EMAR, REVISION, path, curation_mode=CurationMode.OVERRIDE
    )
    assert len(artifacts["mappings"]) == 37
    record = next(r for r in artifacts["mappings"] if r["findspotId"] == 5104)
    assert record["polygonIds"] == [polygon]


def test_a_rejected_conflict_leaves_published_artifacts_untouched(
    tmp_path: Path, default: SiteArtifacts
) -> None:
    output = tmp_path / "published"
    output.mkdir()
    for artifact in MAP_DATA_DIR.glob("emar_*.json"):
        shutil.copy(artifact, output)
    before = {path.name: path.read_bytes() for path in output.iterdir()}
    polygon = default["inventory"][0]["polygonId"]
    path = write_rows(
        tmp_path / "conflict.json", [{**committed_row(5104), "polygonIds": [polygon]}]
    )
    errors = StringIO()
    with redirect_stdout(StringIO()), redirect_stderr(errors):
        exit_code = main(
            [
                "--site",
                "EMAR",
                "--source-revision",
                REVISION,
                "--output-dir",
                str(output),
                "--curated",
                str(path),
            ]
        )
    assert exit_code == 2
    assert "conflict with the committed curation" in errors.getvalue()
    assert {path.name: path.read_bytes() for path in output.iterdir()} == before


def test_the_committed_curation_must_not_alias_a_publication_target(
    tmp_path: Path,
) -> None:
    target = tmp_path / "emar_findspot_polygon_mappings.json"
    shutil.copy(Path(str(EMAR.curated_path)), target)
    config = dataclasses.replace(EMAR, curated_path=target)
    with pytest.raises(ValueError, match="must not alias a publication target"):
        write_site_artifacts(config, tmp_path, REVISION)
    assert target.read_bytes() == Path(str(EMAR.curated_path)).read_bytes()


def test_sequential_supplements_must_be_cumulative(
    tmp_path: Path, default: SiteArtifacts
) -> None:
    polygon = default["inventory"][0]["polygonId"]
    first_rows = [completed(default, 5122, polygon)]
    first = build_site_artifacts(
        EMAR, REVISION, write_rows(tmp_path / "first.json", first_rows)
    )
    assert mapped_ids(first) == mapped_ids(default) | {5122}

    second_rows = [completed(first, 5127, polygon)]
    alone = build_site_artifacts(
        EMAR, REVISION, write_rows(tmp_path / "second.json", second_rows)
    )
    assert 5122 not in mapped_ids(alone)

    cumulative = build_site_artifacts(
        EMAR,
        REVISION,
        write_rows(tmp_path / "cumulative.json", first_rows + second_rows),
    )
    assert mapped_ids(cumulative) == mapped_ids(default) | {5122, 5127}


def test_string_modes_are_validated_at_the_boundary(
    tmp_path: Path, default: SiteArtifacts
) -> None:
    polygon = default["inventory"][0]["polygonId"]
    path = write_rows(
        tmp_path / "conflict.json", [{**committed_row(5104), "polygonIds": [polygon]}]
    )
    with pytest.raises(ValueError, match="conflict with the committed curation"):
        build_site_artifacts(EMAR, REVISION, path, curation_mode="supplement")
    overridden = build_site_artifacts(
        EMAR,
        REVISION,
        path,
        curation_mode="override",
    )
    assert len(overridden["mappings"]) == 37
    for mode in ("overide", "SUPPLEMENT", None, 1):
        with pytest.raises(ValueError, match="Unknown curation mode"):
            build_site_artifacts(EMAR, REVISION, path, curation_mode=cast(str, mode))


def test_an_unknown_mode_is_rejected_before_anything_is_written(
    tmp_path: Path,
) -> None:
    with pytest.raises(ValueError, match="Unknown curation mode"):
        write_site_artifacts(EMAR, tmp_path, REVISION, curation_mode="overide")
    assert list(tmp_path.iterdir()) == []


def test_cumulative_submissions_merge_by_findspot(
    tmp_path: Path, default: SiteArtifacts
) -> None:
    polygon = default["inventory"][0]["polygonId"]
    pending = json.loads(json.dumps(default["curation"]))
    first_rows = [completed(default, 5122, polygon), *pending[1:]]
    assert [row["findspotId"] for row in first_rows] == [5122, 5127]
    first = build_site_artifacts(
        EMAR, REVISION, write_rows(tmp_path / "first.json", first_rows)
    )
    second_rows = [completed(first, 5127, polygon)]

    with pytest.raises(ValueError, match="5127"):
        build_site_artifacts(
            EMAR,
            REVISION,
            write_rows(tmp_path / "concatenated.json", first_rows + second_rows),
        )

    merged = {row["findspotId"]: row for row in first_rows + second_rows}
    cumulative = build_site_artifacts(
        EMAR,
        REVISION,
        write_rows(tmp_path / "merged.json", list(merged.values())),
    )
    assert mapped_ids(cumulative) == mapped_ids(default) | {5122, 5127}
