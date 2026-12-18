import argparse
import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from statistics import mean

from scripts.ci_timings import (
    TimingProfile,
    assign_modules,
    collect_profile,
    median_profile,
    save_profile,
)
from scripts.verify_ci_shards import verify_shards


@dataclass(frozen=True)
class Lane:
    name: str
    shards: int
    profile: str


LANES = (
    Lane("3.11", 5, "cp311.json"),
    Lane("3.12", 3, "cp312.json"),
    Lane("pypy-3.11", 5, "pypy311.json"),
)
WORKERS = 2
SAMPLE_SIZE = 5


def verified_run(root: Path, revision: str) -> dict[str, TimingProfile]:
    folder = root / revision
    expected = {
        f"shard-{lane.name}-{number}"
        for lane in LANES
        for number in range(1, lane.shards + 1)
    }
    if {path.name for path in folder.glob("shard-*")} != expected:
        raise ValueError(f"Unexpected shard inventory on {revision}")
    profiles = {}
    for lane in LANES:
        directories = [
            folder / f"shard-{lane.name}-{number}"
            for number in range(1, lane.shards + 1)
        ]
        verify_shards(directories, revision, WORKERS)
        profiles[lane.name] = collect_profile(directories)
    return profiles


def predicted_loads(
    assignment: TimingProfile, observed: TimingProfile, shards: int
) -> list[float]:
    modules = observed["modules"]
    counts = Counter({path: timing["items"] for path, timing in modules.items()})
    placement = assign_modules(counts, assignment, shards)
    loads = [0.0] * shards
    for module, shard in placement.items():
        loads[shard - 1] += modules[module]["seconds"]
    return loads


def evaluate(lane: Lane, candidate: TimingProfile, directory: Path) -> str:
    path = directory / lane.profile
    current: TimingProfile = json.loads(path.read_text(encoding="utf-8"))
    before = predicted_loads(current, candidate, lane.shards)
    after = predicted_loads(candidate, candidate, lane.shards)
    imbalance = max(before) / mean(before)
    improvement = 1 - max(after) / max(before)
    refresh = imbalance > 1.25 and max(after) <= 0.9 * max(before)
    if refresh:
        save_profile(candidate, path)
    return (
        f"{lane.name} | {imbalance:.2f}× | {max(before):.1f} | {max(after):.1f} | "
        f"{improvement:.1%} | {'Refresh' if refresh else 'Keep'}"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("artifact_root", type=Path)
    parser.add_argument("revisions", nargs="+")
    args = parser.parse_args()
    if len(args.revisions) != SAMPLE_SIZE or len(set(args.revisions)) != SAMPLE_SIZE:
        parser.error(f"Expected {SAMPLE_SIZE} distinct revisions, newest first")
    runs = [verified_run(args.artifact_root, revision) for revision in args.revisions]
    print("### Estimated shard balance\n")
    print("Lane | Peak / mean | Current peak (s) | New peak (s) | Reduction | Decision")
    print("--- | ---: | ---: | ---: | ---: | ---")
    for lane in LANES:
        candidate = median_profile([run[lane.name] for run in runs])
        print(evaluate(lane, candidate, Path("scripts/ci_profiles")))
    print(
        "\nBoth estimates use the same median per-item timings and newest inventory. "
        "These are sums of worker seconds, not elapsed CI time. "
        "Refresh requires a peak above 125% of the mean and at least 10% reduction."
    )


if __name__ == "__main__":
    main()
