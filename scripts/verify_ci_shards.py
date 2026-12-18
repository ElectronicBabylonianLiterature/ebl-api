import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory
from typing import TypedDict, cast

from scripts.ci_timings import collect_profile, save_profile


class Selection(TypedDict):
    shard: int
    collection_count: int
    collection_digest: str
    selected: list[str]


def collection_digest(node_ids: list[str]) -> str:
    return hashlib.sha256("\0".join(sorted(node_ids)).encode()).hexdigest()


class Execution(TypedDict):
    revision: str
    exit_code: int
    completed: list[str]


def read_selection(root: Path, index: int, workers: int) -> Selection:
    expected_names = {f"selection-gw{worker}.json" for worker in range(workers)}
    if {path.name for path in root.glob("selection-*.json")} != expected_names:
        raise ValueError(f"Shard {index} did not report every expected worker")
    manifests = [
        json.loads((root / name).read_text(encoding="utf-8"))
        for name in sorted(expected_names)
    ]
    first = cast(Selection, manifests[0])
    if first["shard"] != index or any(manifest != first for manifest in manifests[1:]):
        raise ValueError(f"Shard {index} has inconsistent worker selections")
    return first


def verify_shards(directories: list[Path], revision: str, workers: int) -> int:
    collection = None
    assigned: set[str] = set()
    for index, directory in enumerate(directories, start=1):
        selection = read_selection(directory, index, workers)
        execution = cast(
            Execution,
            json.loads((directory / "execution.json").read_text(encoding="utf-8")),
        )
        if execution["revision"] != revision or execution["exit_code"] != 0:
            raise ValueError(f"Shard {index} did not pass on {revision}")
        selected = selection["selected"]
        unique = set(selected)
        if (
            not selected
            or len(selected) != len(unique)
            or assigned.intersection(unique)
        ):
            raise ValueError(f"Shard {index} has empty or overlapping selections")
        if Counter(execution["completed"]) != Counter(selected):
            raise ValueError(f"Shard {index} did not execute its exact selection")
        manifest = (selection["collection_count"], selection["collection_digest"])
        if collection is not None and manifest != collection:
            raise ValueError(f"Shard {index} collected a different test inventory")
        collection = manifest
        assigned.update(unique)
    if collection != (len(assigned), collection_digest(list(assigned))):
        raise ValueError(
            "The shard union does not match the complete pytest collection"
        )
    return len(assigned)


def summarize(directories: list[Path], lane: str, count: int, output: Path) -> None:
    durations = [
        json.loads((directory / "execution.json").read_text(encoding="utf-8"))[
            "elapsed"
        ]
        for directory in directories
    ]
    slowest = max(durations)
    with output.open("a", encoding="utf-8") as summary:
        print(
            f"### Python {lane} · {count} tests verified exactly once\n", file=summary
        )
        print("Shard | Pytest seconds\n--- | ---:", file=summary)
        for index, seconds in enumerate(durations, start=1):
            print(f"{index} | {seconds:.1f}", file=summary)
        print(
            f"\nSlowest shard {durations.index(slowest) + 1} took "
            f"{slowest / mean(durations):.2f}× the average. Excludes installation.",
            file=summary,
        )


def combine_coverage(directories: list[Path], output: Path) -> None:
    from coverage import Coverage, CoverageData

    data_files = [str(directory / ".coverage") for directory in directories]
    for path in data_files:
        data = CoverageData(basename=path)
        data.read()
        if not data.measured_files():
            raise ValueError(f"No coverage data in {path}")
    with TemporaryDirectory() as temporary_directory:
        report = Coverage(
            data_file=Path(temporary_directory) / ".coverage", source=["."]
        )
        report.combine(data_paths=data_files, strict=True, keep=True)
        report.xml_report(include=["ebl/*", "scripts/*"], outfile=str(output))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("artifact_root", type=Path)
    parser.add_argument("lane")
    parser.add_argument("shards", type=int)
    parser.add_argument("revision")
    parser.add_argument("--workers", type=int, required=True)
    parser.add_argument("--coverage-output", type=Path)
    parser.add_argument("--profile-output", type=Path)
    parser.add_argument("--summary", type=Path)
    arguments = parser.parse_args()
    directories = [
        arguments.artifact_root / f"shard-{arguments.lane}-{index}"
        for index in range(1, arguments.shards + 1)
    ]
    count = verify_shards(directories, arguments.revision, arguments.workers)
    if arguments.profile_output:
        save_profile(collect_profile(directories), arguments.profile_output)
    if arguments.summary:
        summarize(directories, arguments.lane, count, arguments.summary)
    if arguments.coverage_output:
        combine_coverage(directories, arguments.coverage_output)
    print(f"Verified that all {count} test items ran exactly once")


if __name__ == "__main__":
    main()
