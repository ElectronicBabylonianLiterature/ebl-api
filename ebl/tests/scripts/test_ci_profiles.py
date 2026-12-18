import json
import runpy
import sys
from pathlib import Path

import pytest
import yaml

from scripts import refresh_ci_profiles as refresh
from scripts.ci_timings import (
    ModuleTiming,
    TimingProfile,
    collect_profile,
    median_profile,
    profile_from_modules,
    save_profile,
    shard_timings,
)
from scripts.verify_ci_shards import collection_digest


def profile(seconds: list[float]) -> TimingProfile:
    return profile_from_modules(
        {
            f"{index}.py": ModuleTiming(items=1, seconds=value)
            for index, value in enumerate(seconds)
        }
    )


def test_uses_latest_inventory_and_median_cost_per_item() -> None:
    latest = profile_from_modules(
        {"new.py": {"items": 2, "seconds": 2.0}, "0.py": {"items": 2, "seconds": 80.0}}
    )
    result = median_profile([latest, profile([2, 15]), profile([1, 50])])
    assert result["modules"] == {
        "new.py": {"items": 2, "seconds": 2.0},
        "0.py": {"items": 2, "seconds": 4.0},
    }
    assert result["default_seconds_per_item"] == 1.5


def test_serialized_timings_stay_positive_and_match_the_default(tmp_path: Path) -> None:
    output = tmp_path / "profile.json"
    save_profile(profile([0.0000001, 1.12345678]), output)
    assert json.loads(output.read_text()) == profile([0.0000001, 1.123457])


@pytest.mark.parametrize("duration", [-1, 0, float("inf"), float("nan"), "1", True])
def test_bad_timing_rejected(tmp_path: Path, duration: object) -> None:
    data = {"completed": ["a.py::one"], "seconds": {"a.py": duration}}
    (tmp_path / "execution.json").write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid timing"):
        shard_timings(tmp_path)


def test_timing_keys_and_module_ownership_are_checked(tmp_path: Path) -> None:
    report = tmp_path / "execution.json"
    report.write_text('{"completed":["a::one"],"seconds":{"b":1}}', encoding="utf-8")
    with pytest.raises(ValueError, match="inconsistent timing"):
        shard_timings(tmp_path)
    report.write_text('{"completed":["a::one"],"seconds":{"a":1}}', encoding="utf-8")
    with pytest.raises(ValueError, match="split across shards"):
        collect_profile([tmp_path, tmp_path])


@pytest.mark.parametrize("seconds", [[10, 10, 10, 10], [50, 1, 1, 1], [15, 10, 10, 5]])
def test_no_churn_for_balanced_or_unsplittable_loads(
    tmp_path: Path, seconds: list[float]
) -> None:
    lane = refresh.Lane("sample", 2, "sample.json")
    path = tmp_path / lane.profile
    save_profile(profile([1.0] * 4), path)
    before = path.read_bytes()
    assert refresh.evaluate(lane, profile(seconds), tmp_path).endswith("Keep")
    assert path.read_bytes() == before


def write_run(root: Path, revision: str) -> None:
    for lane in refresh.LANES:
        inventory = [f"{number}.py::test" for number in range(lane.shards * 2)]
        for index in range(lane.shards):
            directory = root / revision / f"shard-{lane.name}-{index + 1}"
            directory.mkdir(parents=True)
            selected = [inventory[index], inventory[index + lane.shards]]
            selection = {
                "collection_digest": collection_digest(inventory),
                "collection_count": len(inventory),
                "selected": selected,
                "shard": index + 1,
            }
            for worker in range(refresh.WORKERS):
                (directory / f"selection-gw{worker}.json").write_text(
                    json.dumps(selection), encoding="utf-8"
                )
            execution = {
                "completed": selected,
                "revision": revision,
                "exit_code": 0,
                "seconds": {
                    node.split("::")[0]: 10 if index == 0 else 1 for node in selected
                },
            }
            (directory / "execution.json").write_text(
                json.dumps(execution), encoding="utf-8"
            )


@pytest.fixture
def history(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    directory = tmp_path / "scripts/ci_profiles"
    directory.mkdir(parents=True)
    for lane in refresh.LANES:
        save_profile(profile([1.0] * (2 * lane.shards)), directory / lane.profile)
    revisions = [str(index) for index in range(refresh.SAMPLE_SIZE)]
    for revision in revisions:
        write_run(tmp_path, revision)
    monkeypatch.setattr(sys, "argv", ["refresh", str(tmp_path), *revisions])
    return directory


def test_refresh_validates_all_lanes_before_writing(
    history: Path, tmp_path: Path
) -> None:
    report = tmp_path / "4/shard-pypy-3.11-5/execution.json"
    data = json.loads(report.read_text(encoding="utf-8"))
    data["revision"] = "wrong"
    report.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="did not pass"):
        refresh.main()
    assert (
        json.loads((history / "cp311.json").read_text())["modules"]["0.py"]["seconds"]
        == 1
    )


def test_refresh_recalculates_all_lanes_and_converges(
    history: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delitem(sys.modules, "scripts.refresh_ci_profiles")
    runpy.run_module("scripts.refresh_ci_profiles", run_name="__main__")
    expected = {path: path.read_bytes() for path in history.glob("*.json")}
    assert len(expected) == 3
    for data in expected.values():
        assert json.loads(data)["modules"]["0.py"]["seconds"] == 10
    refresh.main()
    assert {path: path.read_bytes() for path in expected} == expected


def test_wrong_run_or_shard_count_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        sys, "argv", ["refresh", str(tmp_path), "a", "a", "b", "c", "d"]
    )
    with pytest.raises(SystemExit):
        refresh.main()
    with pytest.raises(ValueError, match="Unexpected shard inventory"):
        refresh.verified_run(tmp_path, "a")


def test_profile_layout_matches_workflow() -> None:
    path = Path(__file__).resolve().parents[3] / ".github/workflows/main.yml"
    workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert int(workflow["env"]["PYTEST_WORKERS"]) == refresh.WORKERS
    jobs = workflow["jobs"]
    shards = jobs["test_shards"]["strategy"]["matrix"]["include"]
    aggregates = jobs["test"]["strategy"]["matrix"]["include"]
    assert {row["check_name"]: row["shard_count"] for row in aggregates} == {
        lane.name: lane.shards for lane in refresh.LANES
    }
    assert len(shards) == sum(lane.shards for lane in refresh.LANES)
    for lane in refresh.LANES:
        selected = [row for row in shards if row["check_name"] == lane.name]
        assert [row["shard"] for row in selected] == list(range(1, lane.shards + 1))
        assert all(
            row["profile"] == lane.profile and row["shard_count"] == lane.shards
            for row in selected
        )
