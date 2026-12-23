from io import StringIO

from pymongo.database import Database

from ebl.tests.media.backfill.test_backfill_cli import captured_main, command


def test_owned_indexes_require_an_existing_fragments_collection(
    database: Database, command_output: StringIO
) -> None:
    arguments = command(
        database, "prepare-indexes", "--confirm-database", database.name, "--owned-only"
    )
    assert captured_main(command_output, arguments) == 1
    assert "The explicit database must contain fragments." in command_output.getvalue()
    assert database.list_collection_names() == []
