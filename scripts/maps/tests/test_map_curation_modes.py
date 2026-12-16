import json
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

import pytest

from scripts.maps.map_artifact_cli import main
from scripts.maps.map_artifact_generator import build_site_artifacts
from scripts.maps.map_artifact_types import SiteArtifacts
from scripts.maps.map_curation_sources import CurationMode
from scripts.maps.map_site_config import SITE_CONFIGS

EMAR = SITE_CONFIGS["EMAR"]
REVISION = "2026-12-16"


@pytest.fixture(scope="module")
def default() -> SiteArtifacts:
    return build_site_artifacts(EMAR, REVISION)


def template(tmp_path: Path, artifacts: SiteArtifacts, completed: int = 0) -> Path:
    rows: list[dict[str, object]] = json.loads(json.dumps(artifacts["curation"]))
    polygon_id = artifacts["inventory"][0]["polygonId"]
    for row in rows[:completed]:
        row.update(polygonIds=[polygon_id], reviewer="Farhan", reviewDate="2026-12-16")
    path = tmp_path / "emar-template.json"
    path.write_text(json.dumps(rows), encoding="utf-8")
    return path


def mapped_ids(artifacts: SiteArtifacts) -> set[int]:
    return {record["findspotId"] for record in artifacts["mappings"]}


def test_default_generation_uses_the_committed_curation(
    default: SiteArtifacts,
) -> None:
    assert len(default["mappings"]) == 37
    assert [row["findspotId"] for row in default["curation"]] == [5122, 5127]


@pytest.mark.parametrize(
    "completed, mappings, pending", [(0, 37, 2), (1, 38, 1), (2, 39, 0)]
)
def test_a_completed_template_supplements_the_site_curation(
    tmp_path: Path,
    default: SiteArtifacts,
    completed: int,
    mappings: int,
    pending: int,
) -> None:
    path = template(tmp_path, default, completed)
    artifacts = build_site_artifacts(EMAR, REVISION, path)
    assert len(artifacts["mappings"]) == mappings
    assert len(artifacts["curation"]) == pending
    assert mapped_ids(default) <= mapped_ids(artifacts)


def test_explicit_rows_override_default_rows_for_the_same_findspot(
    tmp_path: Path, default: SiteArtifacts
) -> None:
    rows = json.loads(Path(str(EMAR.curated_path)).read_text(encoding="utf-8"))
    row = next(row for row in rows if row["findspotId"] == 5104)
    polygon_id = default["inventory"][0]["polygonId"]
    path = tmp_path / "override.json"
    path.write_text(json.dumps([{**row, "polygonIds": [polygon_id]}]), "utf-8")

    artifacts = build_site_artifacts(EMAR, REVISION, path)

    assert len(artifacts["mappings"]) == 37
    record = next(r for r in artifacts["mappings"] if r["findspotId"] == 5104)
    assert record["polygonIds"] == [polygon_id]


def test_passing_the_default_file_explicitly_changes_nothing(
    default: SiteArtifacts,
) -> None:
    assert build_site_artifacts(EMAR, REVISION, EMAR.curated_path) == default


def test_replace_uses_only_the_explicit_file(
    tmp_path: Path, default: SiteArtifacts
) -> None:
    path = template(tmp_path, default, completed=1)
    artifacts = build_site_artifacts(
        EMAR, REVISION, path, curation_mode=CurationMode.REPLACE
    )
    assert mapped_ids(artifacts) == {5122}
    assert len(artifacts["curation"]) == 38


def test_none_resets_every_curated_assignment(default: SiteArtifacts) -> None:
    artifacts = build_site_artifacts(EMAR, REVISION, curation_mode=CurationMode.NONE)
    assert artifacts["mappings"] == ()
    assert len(artifacts["curation"]) == 39


@pytest.mark.parametrize(
    "path, mode, message",
    [
        (Path("x.json"), CurationMode.NONE, "cannot be combined"),
        (None, CurationMode.REPLACE, "needs a curation file"),
    ],
)
def test_inconsistent_mode_and_file_are_rejected(
    path: Path | None, mode: CurationMode, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        build_site_artifacts(EMAR, REVISION, path, curation_mode=mode)


def test_cli_accepts_a_curation_mode(tmp_path: Path) -> None:
    argv = ["--site", "EMAR", "--source-revision", REVISION]
    argv += ["--output-dir", str(tmp_path), "--curation-mode"]
    output, errors = StringIO(), StringIO()
    with redirect_stdout(output), redirect_stderr(errors):
        assert main([*argv, "none"]) == 0
        assert main([*argv, "replace"]) == 2
    assert "Mappings: 0" in output.getvalue()
    assert "needs a curation file" in errors.getvalue()
