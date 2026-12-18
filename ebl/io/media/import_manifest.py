import argparse
from abc import abstractmethod
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional, Protocol, TextIO, cast

from pymongo import MongoClient, ReadPreference
from pymongo.database import Database
from pymongo.errors import PyMongoError

from ebl.errors import DuplicateError
from ebl.media.infrastructure.grid_fs_media_representation_store import (
    GridFsMediaRepresentationStore,
)
from ebl.media.infrastructure.manifest_import import ManifestChecks, ManifestImport
from ebl.media.infrastructure.manifest_outcomes import (
    ItemOutcome,
    ManifestBlocked,
    UncertainCommit,
    summary,
)
from ebl.media.infrastructure.manifest_parsing import (
    Manifest,
    ManifestError,
    parse_manifest,
)
from ebl.media.infrastructure.manifest_lookups import (
    missing_fragments,
    missing_references,
    pending_deletion,
)
from ebl.media.infrastructure.manifest_reconcile import delete_orphans, find_orphans
from ebl.media.infrastructure.mongo_media_repository import MongoMediaRepository

OPERATING_RULES = """
Run imports in an exclusive window: no other media writer may change the
fragments named in the manifest while an import runs, and every API instance
must already run this version. Reports are never overwritten: each run writes a
new timestamped report next to the manifest unless --report names a file that
does not exist yet. After an interrupted apply, run `reconcile` to list staged
representations that no media record references, then `reconcile --delete
--confirm-database <db>` to remove them, and rerun the apply. An `uncertain`
item keeps its staged representations because its transaction may still
commit: wait until the database has settled before reconciling. `outdated`
items already exist with other references, caption or attribution; the import
is create-only, so correct those in the media record. Apply checks database
integrity before any item; a failure there is the report's only line.
"""

CONTROLLED_ERRORS = (
    ValueError,
    OSError,
    PyMongoError,
    ManifestError,
    DuplicateError,
    UncertainCommit,
)


class Connection(Protocol):
    @abstractmethod
    def __enter__(self) -> "Connection":
        raise NotImplementedError

    @abstractmethod
    def __exit__(self, *exc: object) -> Optional[bool]:
        raise NotImplementedError

    @abstractmethod
    def __getitem__(self, name: str) -> Database:
        raise NotImplementedError


ClientFactory = Callable[[str], Connection]


def default_client(uri: str) -> Connection:
    client: MongoClient = MongoClient(
        uri,
        serverSelectionTimeoutMS=10_000,
        connectTimeoutMS=10_000,
        socketTimeoutMS=120_000,
    )
    return cast(Connection, client)


def parser() -> argparse.ArgumentParser:
    argument_parser = argparse.ArgumentParser(
        description="Import media listed in a JSON manifest.",
        epilog=OPERATING_RULES,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    commands = argument_parser.add_subparsers(dest="command", required=True)
    for command in ("dry-run", "apply", "reconcile"):
        command_parser = commands.add_parser(command, epilog=OPERATING_RULES)
        command_parser.add_argument("--manifest", required=True, type=Path)
        command_parser.add_argument("--database", required=True)
        command_parser.add_argument("--uri-env", required=True)
        command_parser.add_argument("--report", type=Path)
        command_parser.add_argument("--confirm-database")
        command_parser.add_argument("--allow-unrestricted", action="store_true")
        if command == "reconcile":
            command_parser.add_argument("--delete", action="store_true")
        else:
            command_parser.add_argument("--images", required=True, type=Path)
    return argument_parser


def writes(arguments: argparse.Namespace) -> bool:
    return arguments.command == "apply" or bool(getattr(arguments, "delete", False))


def check_arguments(arguments: argparse.Namespace) -> tuple[str, Path]:
    if writes(arguments) and arguments.confirm_database != arguments.database:
        raise ValueError("--confirm-database must repeat --database.")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    report = arguments.report or arguments.manifest.with_name(
        f"{arguments.manifest.stem}.{arguments.command}.{stamp}.report.jsonl"
    )
    if report.exists():
        raise ValueError(f"The report {report} already exists; nothing was run.")
    uri = os.environ.get(arguments.uri_env)
    if not uri:
        raise ValueError("The selected MongoDB URI environment variable is unset.")
    return uri, report


def write_line(stream: TextIO, document: dict[str, object]) -> None:
    stream.write(json.dumps(document) + "\n")
    stream.flush()


def run_import(
    arguments: argparse.Namespace,
    database: Database,
    manifest: Manifest,
    stream: TextIO,
) -> list[ItemOutcome]:
    dry_run = arguments.command == "dry-run"
    repository = MongoMediaRepository(database)
    store = GridFsMediaRepresentationStore(database)
    if not dry_run:
        try:
            repository.create_indexes()
            store.create_indexes()
        except Exception as error:
            write_line(
                stream,
                {
                    "stage": "initialization",
                    "outcome": "blocked",
                    "reason": f"database checks failed before any item: {error}",
                },
            )
            raise
    importer = ManifestImport(
        repository,
        store,
        arguments.images,
        ManifestChecks(
            missing_fragments(database),
            missing_references(database),
            pending_deletion(database),
        ),
    )
    outcomes: list[ItemOutcome] = []

    def record(outcome: ItemOutcome) -> None:
        outcomes.append(outcome)
        write_line(stream, outcome.document())

    try:
        if dry_run:
            for outcome in importer.run(manifest, dry_run=True):
                record(outcome)
        else:
            importer.run(manifest, dry_run=False, on_outcome=record)
    except ManifestBlocked as blocked:
        for outcome in blocked.outcomes:
            write_line(stream, outcome.document())
        raise
    except UncertainCommit as uncertain:
        write_line(stream, uncertain.outcome.document())
        raise
    return outcomes


def run_reconcile(
    arguments: argparse.Namespace,
    database: Database,
    manifest: Manifest,
    stream: TextIO,
) -> dict[str, int]:
    orphans = find_orphans(database, manifest)
    for orphan in orphans:
        write_line(stream, orphan.document())
    if arguments.delete:
        delete_orphans(database, GridFsMediaRepresentationStore(database), orphans)
    handles = sum(len(orphan.handles) for orphan in orphans)
    return {"deleted" if arguments.delete else "orphaned": handles}


def execute(
    arguments: argparse.Namespace, client_factory: ClientFactory = default_client
) -> dict[str, object]:
    uri, report = check_arguments(arguments)
    manifest = parse_manifest(
        json.loads(arguments.manifest.read_text("utf-8")),
        allow_unrestricted=arguments.allow_unrestricted,
    )
    with client_factory(uri) as client, report.open("x", encoding="utf-8") as stream:
        database = client[arguments.database].with_options(
            read_preference=ReadPreference.PRIMARY
        )
        counts = (
            run_reconcile(arguments, database, manifest, stream)
            if arguments.command == "reconcile"
            else summary(run_import(arguments, database, manifest, stream))
        )
    return {
        "database": arguments.database,
        "command": arguments.command,
        "counts": counts,
        "report": str(report),
    }


def main(
    argv: Optional[list[str]] = None, client_factory: ClientFactory = default_client
) -> int:
    arguments = parser().parse_args(argv)
    try:
        result = execute(arguments, client_factory)
    except CONTROLLED_ERRORS as error:
        print(f"Media import stopped: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    counts = cast(dict[str, int], result["counts"])
    return 2 if counts.get("blocked") or counts.get("conflicting") else 0


if __name__ == "__main__":
    raise SystemExit(main())
