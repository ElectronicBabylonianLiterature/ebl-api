import json
import os
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import TypedDict, cast

import pytest

from scripts.verify_ci_shards import Selection, collection_digest


class ModuleTiming(TypedDict):
    items: int
    seconds: float


class TimingProfile(TypedDict):
    default_seconds_per_item: float
    modules: dict[str, ModuleTiming]


def assign_modules(
    counts: Counter[str], profile: TimingProfile, shard_count: int
) -> dict[str, int]:
    timings = profile["modules"]
    weights = {
        path: (
            count * timings[path]["seconds"] / timings[path]["items"]
            if path in timings
            else count * profile["default_seconds_per_item"]
        )
        for path, count in counts.items()
    }
    loads = [0.0] * shard_count
    assignments = {}
    for path in sorted(weights, key=lambda path: (-weights[path], path)):
        target = min(range(shard_count), key=loads.__getitem__)
        assignments[path] = target + 1
        loads[target] += weights[path]
    return assignments


@dataclass(eq=False)
class ExecutionLog:
    output: Path
    completed: list[str] = field(default_factory=list)
    seconds: dict[str, float] = field(default_factory=dict)

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        module = report.nodeid.partition("::")[0]
        self.seconds[module] = self.seconds.get(module, 0.0) + report.duration
        if report.when == "teardown":
            self.completed.append(report.nodeid)

    def pytest_sessionfinish(self, exitstatus: pytest.ExitCode) -> None:
        evidence = {
            "revision": os.getenv("GITHUB_SHA"),
            "exit_code": int(exitstatus),
            "completed": self.completed,
            "seconds": self.seconds,
        }
        self.output.write_text(json.dumps(evidence), encoding="utf-8")


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("CI test sharding")
    group.addoption("--ci-shard", type=int, required=True)
    group.addoption("--ci-shard-count", type=int, required=True)
    group.addoption("--ci-shard-profile", type=Path, required=True)
    group.addoption("--ci-shard-output", type=Path, required=True)


def pytest_configure(config: pytest.Config) -> None:
    shard = cast(int, config.getoption("ci_shard"))
    shard_count = cast(int, config.getoption("ci_shard_count"))
    if not 1 <= shard <= shard_count:
        raise pytest.UsageError("Shard must be between 1 and the shard count")
    output = cast(Path, config.getoption("ci_shard_output"))
    output.mkdir(parents=True, exist_ok=True)
    if not hasattr(config, "workerinput"):
        config.pluginmanager.register(ExecutionLog(output / "execution.json"))


def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    profile_path = cast(Path, config.getoption("ci_shard_profile"))
    profile = cast(TimingProfile, json.loads(profile_path.read_text(encoding="utf-8")))
    shard = cast(int, config.getoption("ci_shard"))
    shard_count = cast(int, config.getoption("ci_shard_count"))
    node_ids = [item.nodeid for item in items]
    if len(node_ids) != len(set(node_ids)):
        raise pytest.UsageError("Full collection contains duplicate test identities")
    paths = {
        item.nodeid: item.path.relative_to(config.rootpath).as_posix() for item in items
    }
    assignments = assign_modules(Counter(paths.values()), profile, shard_count)
    selected: list[pytest.Item] = []
    deselected: list[pytest.Item] = []
    for item in items:
        (selected if assignments[paths[item.nodeid]] == shard else deselected).append(
            item
        )
    if not selected:
        raise pytest.UsageError(f"Shard {shard} of {shard_count} is empty")
    selection: Selection = {
        "shard": shard,
        "collection_count": len(node_ids),
        "collection_digest": collection_digest(node_ids),
        "selected": [item.nodeid for item in selected],
    }
    output = cast(Path, config.getoption("ci_shard_output"))
    worker = getattr(config, "workerinput", {}).get("workerid", "main")
    (output / f"selection-{worker}.json").write_text(
        json.dumps(selection), encoding="utf-8"
    )
    config.hook.pytest_deselected(items=deselected)
    items[:] = selected
