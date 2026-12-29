import argparse
import logging
import os
import sys
import time
from typing import Optional, Sequence

from pymongo import MongoClient
from pymongo.database import Database

from ebl.corpus.infrastructure.chapter_lines import ChapterLines
from ebl.io.chapter_lines.backfill import PROGRESS_COLLECTION, Backfill
from ebl.io.chapter_lines.report import BackfillReport, VerificationReport
from ebl.io.chapter_lines.verify import Verification
from ebl.mongo_transaction import supports_transactions

logger = logging.getLogger(__name__)

STANDALONE_EXIT = 2


def get_database() -> Database:
    client: MongoClient = MongoClient(os.environ["MONGODB_URI"])
    return client.get_database(os.environ.get("MONGODB_DB"))


def backfill(database: Database, apply: bool) -> BackfillReport:
    if apply:
        ChapterLines(database).create_indexes()
    report = Backfill(database, BackfillReport()).run(apply)
    report.log(apply)
    return report


def verify(database: Database, apply: bool) -> VerificationReport:
    report = Verification(database, VerificationReport()).run()
    report.log(apply)
    return report


def finish(
    database: Database,
    apply: bool,
    backfill_report: BackfillReport,
    verification: VerificationReport,
) -> bool:
    succeeded = backfill_report.is_complete and not verification.has_problems
    progress = Backfill(database, backfill_report)
    if apply and succeeded:
        progress.clear_progress()
        logger.info("%s: progress marker removed", PROGRESS_COLLECTION)
    elif apply and verification.mismatched_ids:
        progress.forget(verification.mismatched_ids)
        logger.info(
            "%s: %d differing chapters unmarked; the next run replaces them",
            PROGRESS_COLLECTION,
            len(verification.mismatched_ids),
        )
    return succeeded


def migrate(database: Database, apply: bool) -> bool:
    backfill_report = backfill(database, apply)
    verification = verify(database, apply)
    if apply:
        return finish(database, apply, backfill_report, verification)
    return backfill_report.is_complete and not (
        verification.unreadable or verification.orphans or verification.interrupted
    )


def parse_arguments(argv: Optional[Sequence[str]]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Copy the embedded lines of every chapter into chapter_lines, "
            "replacing the chapter's line documents (delete + insert in one "
            "transaction), then verify that the line documents of every chapter "
            "equal its embedded lines. An interrupted --apply run resumes where "
            f"it stopped (progress in {PROGRESS_COLLECTION}); a re-run is safe. "
            "Runs on replica sets only."
        )
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="write the changes; without it the script only reports",
    )
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    arguments = parse_arguments(argv)
    database = get_database()
    if not supports_transactions(database.client):
        logger.error(
            "Refusing to run: the server is not a replica set, so chapter_lines "
            "cannot be written in transactions."
        )
        return STANDALONE_EXIT
    started = time.monotonic()
    succeeded = migrate(database, arguments.apply)
    logger.info("finished in %.1f s", time.monotonic() - started)
    return 0 if succeeded else 1


if __name__ == "__main__":
    sys.exit(main())
