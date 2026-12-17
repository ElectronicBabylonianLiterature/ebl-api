from typing import Any, Mapping, Optional

from pymongo.database import Database
import pytest

from ebl.fragmentarium.application.fragment_fields_schemas import NotesSchema
from ebl.fragmentarium.infrastructure.mongo_fragment_repository import (
    MongoFragmentRepository,
)
from ebl.io.sparse_tokens import migrate as migrate_module
from ebl.io.sparse_tokens.documents import (
    Rewrite,
    TokenFields,
    fragment_token_fields,
    rewrite_document,
)
from ebl.io.sparse_tokens.migrate import migrate
from ebl.io.sparse_tokens.report import CollectionReport
from ebl.io.sparse_tokens.token_keys import needs_sparse_rewrite
from ebl.provenance.application.provenance_service import ProvenanceService
from ebl.tests.fragmentarium.stored_line_shapes import legacy_shape, sparse_tokens
from ebl.tests.io.sparse_token_migration_fixtures import (
    FRAGMENT,
    full_fragment_document,
    markup_document,
    stored_fragment,
)
from ebl.transliteration.application.storage_serialization import (
    storage_serialization,
)
from ebl.transliteration.application.text_schema import TextSchema
from ebl.transliteration.domain.atf_parsers.lark_parser import parse_atf_lark

EDITED_NOTES = {"text": "edited during the run", "parts": []}


def test_legacy_names_in_notes_and_introduction_are_split() -> None:
    legacy = legacy_shape(markup_document())
    document = {"_id": "X.9", "notes": legacy, "introduction": legacy}

    rewrite = rewrite_document(fragment_token_fields(), document)

    assert rewrite is not None
    assert (rewrite.lossless, rewrite.dropped_keys) == (True, frozenset())
    assert set(rewrite.fields) == {"notes", "introduction"}
    assert not needs_sparse_rewrite(rewrite.fields)


def test_a_fragment_with_only_an_introduction_is_rewritten() -> None:
    document = {"_id": "X.9", "introduction": legacy_shape(markup_document())}

    rewrite = rewrite_document(fragment_token_fields(), document)

    assert rewrite is not None
    assert set(rewrite.fields) == {"introduction"}


def test_only_the_fields_that_change_are_rewritten() -> None:
    with storage_serialization():
        text = TextSchema().dump(parse_atf_lark("1. ku"))
    document = {"_id": "X.9", "text": text, "notes": legacy_shape(markup_document())}

    rewrite = rewrite_document(fragment_token_fields(), document)

    assert rewrite is not None
    assert set(rewrite.fields) == {"notes"}


def test_sparse_markup_is_not_rewritten() -> None:
    with storage_serialization():
        rewritten = fragment_token_fields().dump(
            fragment_token_fields().load({"notes": markup_document()})
        )

    assert rewrite_document(fragment_token_fields(), {"_id": 1, **rewritten}) is None


def test_apply_splits_legacy_names_in_notes_and_introduction(
    database: Database,
    seeded_provenance_service: ProvenanceService,
    fragment_repository: MongoFragmentRepository,
) -> None:
    full = full_fragment_document(FRAGMENT, seeded_provenance_service)
    markup = markup_document()
    legacy = legacy_shape(markup)
    database.fragments.insert_one({**full, "notes": legacy, "introduction": legacy})

    [report] = migrate(database, apply=True)

    stored = stored_fragment(database)
    assert report.changed == 1
    assert stored["notes"] == sparse_tokens(markup)
    assert stored["introduction"] == sparse_tokens(markup)
    fragment = fragment_repository.query_by_museum_number(FRAGMENT.number)
    assert fragment.notes == NotesSchema().load(markup)
    assert fragment.introduction.parts == fragment.notes.parts


def test_null_markup_does_not_block_the_other_fields() -> None:
    legacy = legacy_shape(markup_document())
    document = {"_id": "X.9", "notes": None, "introduction": legacy}

    rewrite = rewrite_document(fragment_token_fields(), document)

    assert rewrite is not None
    assert rewrite.lossless
    assert set(rewrite.fields) == {"introduction"}


def edit_notes_after_reading(
    monkeypatch: pytest.MonkeyPatch, database: Database
) -> None:
    checked_rewrite = migrate_module.checked_rewrite

    def read_then_edit(
        token_fields: TokenFields,
        document: Mapping[str, Any],
        report: CollectionReport,
        full_check: bool,
    ) -> Optional[Rewrite]:
        rewrite = checked_rewrite(token_fields, document, report, full_check)
        database.fragments.update_one(
            {"_id": document["_id"]}, {"$set": {"notes": EDITED_NOTES}}
        )
        return rewrite

    monkeypatch.setattr(migrate_module, "checked_rewrite", read_then_edit)


def test_a_fragment_edited_during_the_run_is_not_overwritten(
    database: Database,
    seeded_provenance_service: ProvenanceService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    full = full_fragment_document(FRAGMENT, seeded_provenance_service)
    database.fragments.insert_one({**full, "notes": legacy_shape(markup_document())})
    edit_notes_after_reading(monkeypatch, database)

    [report] = migrate(database, apply=True)

    assert (report.changed, report.written, report.not_found) == (1, 0, 1)
    assert stored_fragment(database)["notes"] == EDITED_NOTES
