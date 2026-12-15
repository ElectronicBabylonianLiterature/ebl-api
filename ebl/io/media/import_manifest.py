"""Import media listed in a JSON manifest.

    python -m ebl.io.media.import_manifest dry-run \
        --manifest copies.json --images ./copies --database ebldev --uri-env MONGODB_URI
    python -m ebl.io.media.import_manifest apply \
        --manifest copies.json --images ./copies --database ebldev --uri-env MONGODB_URI \
        --confirm-database ebldev

A dry run validates every item (image, fragments, bibliography, scopes) and
reports what an apply would do, without writing anything. Items whose import
source is already present are skipped, so an interrupted apply can be rerun.
"""

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Sequence

from pymongo import MongoClient
from pymongo.errors import PyMongoError

from ebl.media.infrastructure.grid_fs_media_representation_store import (
    GridFsMediaRepresentationStore,
)
from ebl.media.infrastructure.manifest_import import (
    ManifestError,
    ManifestImport,
    parse_manifest,
    summary,
)
from ebl.media.infrastructure.mongo_media_repository import MongoMediaRepository
from ebl.transliteration.domain.museum_number import MuseumNumber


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
        if command == "apply":
            command_parser.add_argument("--confirm-database", required=True)
    return argument_parser


def missing_fragments(database):
    def find(numbers: Sequence[MuseumNumber]) -> set:
        ids = [str(number) for number in numbers]
        present = {
            document["_id"]
            for document in database["fragments"].find(
                {"_id": {"$in": ids}}, {"_id": 1}
            )
        }
        return {number for number in numbers if str(number) not in present}

    return find


def missing_references(database):
    def find(ids: Sequence[str]) -> set:
        present = {
            document["_id"]
            for document in database["bibliography"].find(
                {"_id": {"$in": list(ids)}}, {"_id": 1}
            )
        }
        return set(ids) - present

    return find


def execute(arguments: argparse.Namespace) -> dict:
    if (
        arguments.command == "apply"
        and arguments.confirm_database != arguments.database
    ):
        raise ValueError("--confirm-database must repeat --database.")
    uri = os.environ.get(arguments.uri_env)
    if not uri:
        raise ValueError("The selected MongoDB URI environment variable is unset.")
    manifest = parse_manifest(json.loads(arguments.manifest.read_text("utf-8")))
    client: MongoClient = MongoClient(uri, serverSelectionTimeoutMS=10000)
    with client:
        database = client[arguments.database]
        repository = MongoMediaRepository(database)
        dry_run = arguments.command == "dry-run"
        if not dry_run:
            repository.assert_writable_topology()
        importer = ManifestImport(
            repository,
            GridFsMediaRepresentationStore(database),
            arguments.images,
            missing_fragments=missing_fragments(database),
            missing_references=missing_references(database),
        )
        outcomes = importer.run(manifest, dry_run=dry_run)
    report = arguments.report or arguments.manifest.with_suffix(
        f".{arguments.command}.report.json"
    )
    report.write_text(
        json.dumps([outcome.document() for outcome in outcomes], indent=1),
        "utf-8",
    )
    return {
        "database": arguments.database,
        "command": arguments.command,
        "counts": summary(outcomes),
        "report": str(report),
    }


def main(argv: list[str] | None = None) -> int:
    try:
        result = execute(parser().parse_args(argv))
    except (ValueError, OSError, PyMongoError, ManifestError) as error:
        print(f"Media import stopped: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 2 if result["counts"].get("blocked") else 0


if __name__ == "__main__":
    raise SystemExit(main())
