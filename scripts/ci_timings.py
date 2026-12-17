import json
import math
from collections import Counter
from pathlib import Path
from statistics import median
from typing import TypedDict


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


def profile_from_modules(modules: dict[str, ModuleTiming]) -> TimingProfile:
    seconds = sum(row["seconds"] for row in modules.values())
    count = sum(row["items"] for row in modules.values())
    return {"default_seconds_per_item": seconds / count, "modules": modules}


def shard_timings(directory: Path) -> dict[str, ModuleTiming]:
    report = json.loads((directory / "execution.json").read_text(encoding="utf-8"))
    counts = Counter(node.partition("::")[0] for node in report["completed"])
    seconds = report["seconds"]
    if seconds.keys() != counts.keys():
        raise ValueError(f"{directory} has inconsistent timing evidence")
    timings: dict[str, ModuleTiming] = {}
    for module, count in counts.items():
        duration = seconds[module]
        if (
            type(duration) not in (int, float)
            or not math.isfinite(duration)
            or duration <= 0
        ):
            raise ValueError(f"Invalid timing for {module}")
        timings[module] = {"items": count, "seconds": duration}
    return timings


def collect_profile(directories: list[Path]) -> TimingProfile:
    modules: dict[str, ModuleTiming] = {}
    for directory in directories:
        for module, timing in shard_timings(directory).items():
            if module in modules:
                raise ValueError(f"Module split across shards: {module}")
            modules[module] = timing
    return profile_from_modules(modules)


def median_profile(history: list[TimingProfile]) -> TimingProfile:
    modules: dict[str, ModuleTiming] = {}
    for module, latest in history[0]["modules"].items():
        samples = [
            row["seconds"] / row["items"]
            for profile in history
            if (row := profile["modules"].get(module)) is not None
        ]
        count = latest["items"]
        modules[module] = {"items": count, "seconds": median(samples) * count}
    return profile_from_modules(modules)


def save_profile(profile: TimingProfile, output: Path) -> None:
    rounded = {
        module: ModuleTiming(
            items=timing["items"],
            seconds=round(timing["seconds"], 6) or timing["seconds"],
        )
        for module, timing in profile["modules"].items()
    }
    entries = [
        f"    {json.dumps(module)}: {json.dumps(timing, separators=(',', ':'))}"
        for module, timing in sorted(rounded.items())
    ]
    default = profile_from_modules(rounded)["default_seconds_per_item"]
    output.write_text(
        '{\n  "default_seconds_per_item": '
        + str(default)
        + ',\n  "modules": {\n'
        + ",\n".join(entries)
        + "\n  }\n}\n",
        encoding="utf-8",
    )
