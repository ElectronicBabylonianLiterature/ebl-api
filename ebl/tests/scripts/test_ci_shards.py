import json
import os
import runpy
import sys
from pathlib import Path
from collections import Counter
from unittest.mock import Mock

import pytest
from coverage import CoverageData

from scripts.ci_shards import (
    TimingProfile,
    assign_modules,
    pytest_collection_modifyitems,
)
from scripts.verify_ci_shards import (
    collection_digest,
    combine_coverage,
    main,
    verify_shards,
)

pytest_plugins = ["pytester"]

REVISION = "test-revision"
NODE_IDS = ["test_alpha.py::test_alpha", "test_beta.py::test_beta"]
PROFILE: TimingProfile = {
    "default_seconds_per_item": 3.0,
    "modules": {"test_alpha.py": {"items": 1, "seconds": 9.0}},
}


def test_module_weights_include_unprofiled_items() -> None:
    counts = Counter({"test_alpha.py": 2, "test_beta.py": 4, "test_other.py": 1})
    assert assign_modules(counts, PROFILE, 2) == {
        "test_alpha.py": 1,
        "test_beta.py": 2,
        "test_other.py": 2,
    }


def shard_arguments(pytester: pytest.Pytester, shard: int, output: Path) -> list[str]:
    profile = pytester.path / "weights.json"
    profile.write_text(json.dumps(PROFILE), encoding="utf-8")
    return [
        "-p",
        "scripts.ci_shards",
        "--ci-shard",
        str(shard),
        "--ci-shard-count",
        "2",
        "--ci-shard-profile",
        str(profile),
        "--ci-shard-output",
        str(output),
    ]


def test_xdist_shards_report_disjoint_completion(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository = str(Path(__file__).resolve().parents[3])
    monkeypatch.setenv("PYTHONPATH", repository)
    monkeypatch.setenv("GITHUB_SHA", REVISION)
    pytester.makepyfile(
        test_alpha="def test_alpha(): pass", test_beta="def test_beta(): pass"
    )
    directories = [pytester.path / f"shard-local-{index}" for index in (1, 2)]
    for index, directory in enumerate(directories, start=1):
        run = pytester.runpytest_subprocess(
            "-n",
            "2",
            "--max-worker-restart=0",
            *shard_arguments(pytester, index, directory),
        )
        run.assert_outcomes(passed=1)

    assert verify_shards(directories, REVISION, 2) == 2
    profile = pytester.path / "refreshed.json"
    monkeypatch.setattr(
        "sys.argv",
        [
            "verify",
            os.fspath(pytester.path),
            "local",
            "2",
            REVISION,
            "--workers",
            "2",
            "--profile-output",
            os.fspath(profile),
            "--summary",
            os.fspath(pytester.path / "summary"),
        ],
    )
    monkeypatch.delitem(sys.modules, "scripts.verify_ci_shards")
    runpy.run_module("scripts.verify_ci_shards", run_name="__main__")
    summary = (pytester.path / "summary").read_text(encoding="utf-8")
    assert "2 tests verified exactly once" in summary
    assert "Slowest shard" in summary
    timings = json.loads(profile.read_text(encoding="utf-8"))
    modules = timings["modules"]
    assert set(modules) == {"test_alpha.py", "test_beta.py"}
    assert all(row["items"] == 1 and row["seconds"] > 0 for row in modules.values())
    expected = sum(row["seconds"] for row in modules.values()) / 2
    assert timings["default_seconds_per_item"] == expected


def test_serial_shard_plugin_checks_collection(pytester: pytest.Pytester) -> None:
    pytester.makepyfile(
        test_alpha="def test_alpha(): pass", test_beta="def test_beta(): pass"
    )
    invalid = pytester.runpytest_inprocess(
        *shard_arguments(pytester, 0, pytester.path / "invalid")
    )
    assert invalid.ret == pytest.ExitCode.USAGE_ERROR
    valid = pytester.runpytest_inprocess(
        *shard_arguments(pytester, 1, pytester.path / "valid")
    )
    valid.assert_outcomes(passed=1, deselected=1)
    empty = pytester.runpytest_inprocess(
        *shard_arguments(pytester, 2, pytester.path / "empty"), "test_alpha.py"
    )
    assert empty.ret == pytest.ExitCode.USAGE_ERROR


def test_duplicate_node_ids_are_rejected(tmp_path: Path) -> None:
    profile = tmp_path / "weights.json"
    profile.write_text(json.dumps(PROFILE), encoding="utf-8")
    config = Mock(spec=pytest.Config)
    config.getoption.side_effect = {
        "ci_shard_profile": profile,
        "ci_shard": 1,
        "ci_shard_count": 1,
    }.__getitem__
    item = Mock(spec=pytest.Item, nodeid=NODE_IDS[0])
    with pytest.raises(pytest.UsageError, match="duplicate test identities"):
        pytest_collection_modifyitems(config, [item, item])


def write_shard(
    directory: Path, index: int, selected: list[str], collection: list[str]
) -> None:
    directory.mkdir()
    selection = {
        "shard": index,
        "collection_count": len(collection),
        "collection_digest": collection_digest(collection),
        "selected": selected,
    }
    (directory / "selection-gw0.json").write_text(
        json.dumps(selection), encoding="utf-8"
    )
    (directory / "execution.json").write_text(
        json.dumps({"revision": REVISION, "exit_code": 0, "completed": selected}),
        encoding="utf-8",
    )


@pytest.mark.parametrize(
    "evidence,field,value,message",
    [
        ("selection-gw0.json", "shard", 2, "worker selections"),
        (
            "selection-gw0.json",
            "collection_digest",
            "other",
            "different test inventory",
        ),
        (
            "selection-gw0.json",
            "selected",
            [NODE_IDS[0], NODE_IDS[0]],
            "overlapping selections",
        ),
        ("execution.json", "revision", "other", "did not pass"),
        ("execution.json", "exit_code", 1, "did not pass"),
        ("execution.json", "completed", [], "exact selection"),
    ],
)
def test_verification_rejects_incorrect_evidence(
    tmp_path: Path, evidence: str, field: str, value: object, message: str
) -> None:
    first, second = tmp_path / "first", tmp_path / "second"
    write_shard(first, 1, NODE_IDS[:1], NODE_IDS)
    write_shard(second, 2, NODE_IDS[1:], NODE_IDS)
    report = first / evidence
    data = json.loads(report.read_text(encoding="utf-8"))
    data[field] = value
    report.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(ValueError, match=message):
        verify_shards([first, second], REVISION, 1)


def test_verification_rejects_missing_workers_and_tests(tmp_path: Path) -> None:
    directory = tmp_path / "shard"
    write_shard(directory, 1, NODE_IDS[:1], NODE_IDS)
    with pytest.raises(ValueError, match="expected worker"):
        verify_shards([directory], REVISION, 2)
    with pytest.raises(ValueError, match="complete pytest collection"):
        verify_shards([directory], REVISION, 1)


def test_combine_coverage_keeps_source_scope_and_all_shards(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "ebl" / "sample.py"
    source.parent.mkdir()
    source.write_text("first = 1\nsecond = 2\n", encoding="utf-8")
    output = tmp_path / "coverage.xml"
    parent_data = tmp_path / ".coverage"
    parent_data.write_bytes(b"parent coverage")
    monkeypatch.setenv("COVERAGE_FILE", os.fspath(parent_data))
    directories = [tmp_path / "shard-local-1", tmp_path / "shard-local-2"]
    for line, directory in enumerate(directories, start=1):
        write_shard(directory, line, [NODE_IDS[line - 1]], NODE_IDS)
        data = CoverageData(basename=os.fspath(directory / ".coverage"))
        data.add_lines({os.fspath(source): {line}})
        data.write()
    monkeypatch.setattr(
        "sys.argv",
        [
            "verify",
            os.fspath(tmp_path),
            "local",
            "2",
            REVISION,
            "--workers",
            "1",
            "--coverage-output",
            os.fspath(output),
        ],
    )
    main()
    report = output.read_text(encoding="utf-8")
    assert 'filename="ebl/sample.py"' in report
    assert 'number="1" hits="1"' in report
    assert 'number="2" hits="1"' in report
    assert parent_data.read_bytes() == b"parent coverage"

    (directories[0] / ".coverage").unlink()
    with pytest.raises(ValueError, match="No coverage data"):
        combine_coverage(directories, output)
