from contextlib import nullcontext
import sys

import pytest
from pymongo import ReadPreference

from ebl.corpus.application.schemas import ChapterSchema
from ebl.fragmentarium.infrastructure.canonical_signs import (
    CODES,
    FIELD,
    INDEX,
    QUERY_COLLATION,
    VERSION,
    stored_with_signs,
)
from ebl.io.fragments.canonical_index import set_guard
from ebl.io import sign_streams
from ebl.io.sign_streams import maintain, sign_list_digest
from ebl.tests.factories.corpus import ChapterFactory, ManuscriptFactory
from ebl.tests.factories.corpus_lines import (
    LineFactory,
    LineVariantFactory,
    ManuscriptLineFactory,
)
from ebl.transliteration.application.text_schema import TextSchema
from ebl.transliteration.domain.atf_parsers.lark_parser import parse_atf_lark
from ebl.transliteration.domain.text import Text


@pytest.fixture
def imported(database):
    database.signs.insert_one(
        {
            "_id": "MA",
            "lists": [{"name": "ABZ", "number": "123"}],
            "values": [{"value": "ma", "subIndex": 1}],
        }
    )
    return sign_list_digest(database)


def fragment():
    return stored_with_signs(
        {
            "_id": "K.5",
            "signs": "OLD",
            "text": TextSchema().dump(parse_atf_lark("1. ma ma\n2. ma")),
            "authorizedScopes": ["read:private-fragments"],
        }
    )


def test_offline_fragment_repair_is_atomic_and_idempotent(database, imported):
    source = database.fragments
    source.insert_one(fragment())
    source.create_index(CODES, name=INDEX, collation=QUERY_COLLATION)
    set_guard(source, False)
    set_guard(source, True)
    before = source.find_one()
    inspected = list(maintain(database, "fragments"))
    assert inspected[0]["signList"] == imported
    assert inspected[-1] == {"scanned": 1, "stale": 1}
    assert source.find_one() == before
    assert list(maintain(database, "fragments", repair=imported))[-1]["published"] == 1
    assert source.find_one() == stored_with_signs(
        {**before, "signs": "ABZ123 ABZ123\nABZ123"}
    )
    assert list(maintain(database, "fragments", repair=imported))[-1] == {
        "scanned": 1,
        "current": 1,
    }
    database.signs.update_one({}, {"$set": {"lists.0.number": "345"}})
    with pytest.raises(ValueError, match="digest"):
        list(maintain(database, "fragments", repair=imported))
    assert source.find_one()["signs"] == "ABZ123 ABZ123\nABZ123"
    assert list(maintain(database, "fragments"))[-1]["stale"] == 1


def test_chapter_repair_uses_manuscript_lines_colophon_and_unplaced_lines(
    database,
    imported,
    seeded_provenance_service,
):
    manuscript = ManuscriptFactory.build(
        id=1,
        colophon=parse_atf_lark("1. ma ma"),
        unplaced_lines=parse_atf_lark("1. ma ma ma"),
        references=(),
    )
    line = ManuscriptLineFactory.build(
        manuscript_id=1, line=parse_atf_lark("1. ma").text_lines[0]
    )
    variant = LineVariantFactory.build(manuscripts=[line])
    chapter = ChapterFactory.build(
        manuscripts=[manuscript],
        lines=[LineFactory.build(variants=[variant])],
        signs=("OLD",),
    )
    source = database.chapters
    document = ChapterSchema().dump(chapter)
    assert isinstance(document, dict)
    source.insert_one({**document, "_cacheRevision": "old"})
    before = source.find_one()
    assert list(maintain(database, "chapters"))[-1]["stale"] == 1
    assert source.find_one() == before
    assert list(maintain(database, "chapters", repair=imported))[-1]["published"] == 1
    result = source.find_one()
    assert result["_cacheRevision"] != "old"
    assert result == {
        **before,
        "_cacheRevision": result["_cacheRevision"],
        "signs": ["ABZ123\nABZ123 ABZ123\nABZ123 ABZ123 ABZ123"],
    }
    assert list(maintain(database, "chapters"))[-1] == {"scanned": 1, "current": 1}


@pytest.mark.parametrize("removed", [True, False])
def test_repair_preserves_a_missing_manuscript_source(
    database, imported, seeded_provenance_service, removed
):
    manuscripts = [
        ManuscriptFactory.build(
            id=1, references=(), colophon=parse_atf_lark("1. ma"), unplaced_lines=Text()
        )
    ]
    if not removed:
        manuscripts.append(
            ManuscriptFactory.build(
                id=2, references=(), colophon=Text(), unplaced_lines=Text()
            )
        )
    chapter = ChapterFactory.build(
        manuscripts=manuscripts, lines=[], signs=("OLD", "MISSING")
    )
    database.chapters.insert_one(ChapterSchema().dump(chapter))
    before = database.chapters.find_one()
    result = list(maintain(database, "chapters", repair=imported))
    assert result[1]["blockedBy"] == "DataError"
    assert database.chapters.find_one() == before


def test_malformed_future_and_unresolved_rows_are_preserved(database, imported):
    db = database.fragments
    db.insert_many(
        [
            {"_id": 1, "signs": "OLD"},
            {"_id": 2, "signs": "OLD", "text": {"lines": []}},
            {
                "_id": 3,
                "signs": "OLD",
                "text": TextSchema().dump(parse_atf_lark("1. ta")),
            },
            {**fragment(), FIELD: {"version": VERSION + 1}},
            {"_id": 4},
        ]
    )
    before = list(db.find())
    assert list(maintain(database, "fragments", repair=imported))[-1] == {
        "scanned": 5,
        "blocked": 4,
        "current": 1,
    }
    assert list(db.find()) == before


def test_concurrent_source_change_stops_repair(database, imported):
    database.fragments.insert_one(fragment())
    work = maintain(database, "fragments", repair=imported)
    next(work)
    assert next(work)["status"] == "stale"
    database.fragments.update_one({}, {"$set": {"text.lines": []}})
    with pytest.raises(ValueError, match="Source changed"):
        list(work)
    assert database.fragments.find_one()["signs"] == "OLD"


def test_repair_stops_on_sign_import_during_scan(database, imported):
    database.fragments.insert_one(fragment())
    work = maintain(database, "fragments", repair=imported)
    next(work)
    assert next(work)["status"] == "stale"
    database.signs.update_one({}, {"$set": {"lists.0.number": "345"}})
    with pytest.raises(ValueError, match="Sign list changed"):
        list(work)
    assert database.fragments.find_one()["signs"] == "OLD"


def test_requires_a_sign_list_and_primary(database):
    with pytest.raises(ValueError, match="empty sign list"):
        list(maintain(database, "chapters"))
    with pytest.raises(ValueError, match="primary reads"):
        list(
            maintain(
                database.with_options(read_preference=ReadPreference.SECONDARY),
                "fragments",
            )
        )


def test_cli_is_read_only_without_a_reviewed_digest(
    database, imported, monkeypatch, capsys
):
    database.fragments.insert_one(fragment())
    monkeypatch.setattr(
        sign_streams, "MongoClient", lambda _: nullcontext(database.client)
    )
    monkeypatch.setenv("MONGODB_URI", "mongodb://maintenance.invalid")
    monkeypatch.setenv("MONGODB_DB", database.name)
    monkeypatch.setattr(sys, "argv", ["sign_streams", "fragments"])
    with pytest.raises(SystemExit) as exc:
        sign_streams.main()
    assert exc.value.code == 1
    assert imported in capsys.readouterr().out
    assert database.fragments.find_one()["signs"] == "OLD"
    monkeypatch.setattr(
        sys, "argv", ["sign_streams", "fragments", "--repair", imported]
    )
    sign_streams.main()
    assert '"published": 1' in capsys.readouterr().out
