"""Import media listed in a JSON manifest.

    python -m ebl.io.media.import_manifest dry-run \
        --manifest copies.json --images ./copies --database ebldev --uri-env MONGODB_URI
    python -m ebl.io.media.import_manifest apply \
        --manifest copies.json --images ./copies --database ebldev --uri-env MONGODB_URI \
        --confirm-database ebldev

A dry run validates every item (image, fragments, bibliography, scopes) and
reports what an apply would do, without writing anything. An apply writes
nothing if any item is blocked. Items already imported are skipped, so an
interrupted apply can be rerun. The per-item report is written as JSON lines,
one line per item as it completes.
"""

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Callable, Optional, Protocol, Sequence, TextIO, cast

from pymongo import MongoClient
from pymongo.database import Database
from pymongo.errors import PyMongoError

from ebl.media.infrastructure.grid_fs_media_representation_store import (
    GridFsMediaRepresentationStore,
)
from ebl.media.infrastructure.manifest_import import (
    ItemOutcome,
    ManifestBlocked,
    ManifestImport,
    summary,
)
from ebl.media.infrastructure.manifest_parsing import ManifestError, parse_manifest
from ebl.media.infrastructure.mongo_media_repository import MongoMediaRepository
from ebl.transliteration.domain.museum_number import MuseumNumber


class Connection(Protocol):
    def __enter__(self) -> "Connection":
        """Open the connection."""
        raise NotImplementedError

    def __exit__(self, *exc: object) -> Optional[bool]:
        """Close the connection."""

    def __getitem__(self, name: str) -> Database:
        """Return the named database."""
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
        description="Import media listed in a JSON manifest."
    )
    commands = argument_parser.add_subparsers(dest="command", required=True)
    for command in ("dry-run", "apply"):
        command_parser = commands.add_parser(command)
        command_parser.add_argument("--manifest", required=True, type=Path)
        command_parser.add_argument("--images", required=True, type=Path)
        command_parser.add_argument("--database", required=True)
        command_parser.add_argument("--uri-env", required=True)
        command_parser.add_argument("--report", type=Path)
        command_parser.add_argument(
            "--allow-unrestricted",
            action="store_true",
            help="accept items without authorizedScopes (readable by everyone)",
        )
        if command == "apply":
            command_parser.add_argument("--confirm-database", required=True)
    return argument_parser


def missing_fragments(
    database: Database,
) -> Callable[[Sequence[MuseumNumber]], set[MuseumNumber]]:
    def find(numbers: Sequence[MuseumNumber]) -> set[MuseumNumber]:
        ids = [str(number) for number in numbers]
        present = {
            document["_id"]
            for document in database["fragments"].find(
                {"_id": {"$in": ids}}, {"_id": 1}
            )
        }
        return {number for number in numbers if str(number) not in present}

    return find


def missing_references(database: Database) -> Callable[[Sequence[str]], set[str]]:
    def find(ids: Sequence[str]) -> set[str]:
        present = {
            document["_id"]
            for document in database["bibliography"].find(
                {"_id": {"$in": list(ids)}}, {"_id": 1}
            )
        }
        return set(ids) - present

    return find


def check_arguments(arguments: argparse.Namespace) -> tuple[str, Path]:
    if (
        arguments.command == "apply"
        and arguments.confirm_database != arguments.database
    ):
        raise ValueError("--confirm-database must repeat --database.")
    report = arguments.report or arguments.manifest.with_suffix(
        f".{arguments.command}.report.jsonl"
    )
    if report.resolve() == arguments.manifest.resolve():
        raise ValueError("--report must not overwrite the manifest.")
    uri = os.environ.get(arguments.uri_env)
    if not uri:
        raise ValueError("The selected MongoDB URI environment variable is unset.")
    return uri, report


def write_outcome(stream: TextIO, outcome: ItemOutcome) -> None:
    stream.write(json.dumps(outcome.document()) + "\n")
    stream.flush()


def execute(
    arguments: argparse.Namespace, client_factory: ClientFactory = default_client
) -> dict:
    uri, report = check_arguments(arguments)
    manifest = parse_manifest(
        json.loads(arguments.manifest.read_text("utf-8")),
        allow_unrestricted=arguments.allow_unrestricted,
    )
    dry_run = arguments.command == "dry-run"
    outcomes: list[ItemOutcome] = []
    with client_factory(uri) as client, report.open("w", encoding="utf-8") as stream:
        database = client[arguments.database]
        repository = MongoMediaRepository(database)
        store = GridFsMediaRepresentationStore(database)
        if not dry_run:
            repository.create_indexes()
            store.create_indexes()
        importer = ManifestImport(
            repository,
            store,
            arguments.images,
            missing_fragments=missing_fragments(database),
            missing_references=missing_references(database),
        )

        def record(outcome: ItemOutcome) -> None:
            outcomes.append(outcome)
            write_outcome(stream, outcome)

        try:
            if dry_run:
                for outcome in importer.run(manifest, dry_run=True):
                    record(outcome)
            else:
                importer.run(manifest, dry_run=False, on_outcome=record)
        except ManifestBlocked as blocked:
            for outcome in blocked.outcomes:
                write_outcome(stream, outcome)
            raise
    return {
        "database": arguments.database,
        "command": arguments.command,
        "counts": summary(outcomes),
        "report": str(report),
    }


def main(
    argv: Optional[list[str]] = None, client_factory: ClientFactory = default_client
) -> int:
    arguments = parser().parse_args(argv)
    try:
        result = execute(arguments, client_factory)
    except (ValueError, OSError, PyMongoError, ManifestError) as error:
        print(f"Media import stopped: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 2 if result["counts"].get("blocked") else 0


if __name__ == "__main__":
    raise SystemExit(main())
