import runpy
import sys
from io import StringIO

import pytest
from pymongo.database import Database

from ebl.corpus.application.schemas import ChapterSchema
from ebl.fragmentarium.infrastructure.canonical_signs import stored_with_signs
from ebl.io import sign_streams
from ebl.io.sign_streams import maintain, sign_list_digest
from ebl.tests.factories.corpus import ChapterFactory, ManuscriptFactory
from ebl.transliteration.application.text_schema import TextSchema
from ebl.transliteration.domain.atf_parsers.lark_parser import parse_atf_lark
from ebl.transliteration.domain.text import Text


@pytest.fixture
def reviewed_digest(database: Database) -> str:
    database.signs.insert_one(
        {
            "_id": "MA",
            "values": [{"value": "ma", "subIndex": 1}],
            "lists": [{"name": "ABZ", "number": "123"}],
        }
    )
    return sign_list_digest(database)


def stale_fragment(number: str, line: str = "1. ma") -> dict:
    return stored_with_signs(
        {
            "_id": number,
            "text": TextSchema().dump(parse_atf_lark(line)),
            "signs": "OLD",
        }
    )


@pytest.mark.parametrize(
    "target,batch_size", [("signs", 1), ("fragments", 0), ("chapters", 1001)]
)
def test_invalid_maintenance_arguments_fail_before_scan(
    database: Database, target: str, batch_size: int
) -> None:
    with pytest.raises(ValueError, match="Choose fragments or chapters"):
        next(maintain(database, target, batch_size=batch_size))


def test_full_batch_is_published_before_next_stale_report(
    database: Database, reviewed_digest: str
) -> None:
    database.fragments.insert_many(
        [stale_fragment("K.1"), stale_fragment("K.2", "1. ma ma")]
    )
    first, second = database.fragments.find().sort("_id", 1)
    repair = maintain(database, "fragments", repair=reviewed_digest, batch_size=1)
    header = next(repair)
    reports = [next(repair), next(repair)]
    assert header["repair"] is True
    assert reports == [
        {"id": "K.1", "status": "stale"},
        {"id": "K.2", "status": "stale"},
    ]
    assert database.fragments.find_one({"_id": "K.1"}) == stored_with_signs(
        {**first, "signs": "ABZ123"}
    )
    assert database.fragments.find_one({"_id": "K.2"}) == second
    summary = list(repair)
    assert summary == [{"scanned": 2, "stale": 2, "published": 2}]
    assert database.fragments.find_one({"_id": "K.2"}) == stored_with_signs(
        {**second, "signs": "ABZ123 ABZ123"}
    )


def test_sign_import_after_final_write_prevents_success_report(
    database: Database, reviewed_digest: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    database.fragments.insert_one(stale_fragment("K.3"))
    fragment = database.fragments.find_one()
    assert fragment is not None

    def digest_after_import(source: Database) -> str:
        if source.fragments.find_one({"signs": "ABZ123"}):
            source.signs.update_one({"_id": "MA"}, {"$set": {"lists.0.number": "456"}})
        return sign_list_digest(source)

    monkeypatch.setattr(sign_streams, "sign_list_digest", digest_after_import)
    repair = maintain(database, "fragments", repair=reviewed_digest, batch_size=1000)
    header = next(repair)
    report = next(repair)
    assert header["signList"] == reviewed_digest
    assert report["status"] == "stale"
    with pytest.raises(ValueError, match="Sign list changed during repair"):
        next(repair)
    assert database.fragments.find_one() == stored_with_signs(
        {**fragment, "signs": "ABZ123"}
    )
    assert sign_list_digest(database) != reviewed_digest


@pytest.mark.usefixtures("seeded_provenance_service")
@pytest.mark.parametrize("colophon", ["1. ma ta", ""])
def test_blocked_chapter_keeps_its_stream_and_revision(
    database: Database, reviewed_digest: str, colophon: str
) -> None:
    manuscript = ManuscriptFactory.build(
        id=1,
        references=(),
        colophon=parse_atf_lark(colophon) if colophon else Text(),
        unplaced_lines=Text(),
    )
    chapter = ChapterFactory.build(manuscripts=[manuscript], lines=[], signs=("OLD",))
    document = ChapterSchema().dump(chapter)
    assert isinstance(document, dict)
    if not colophon:
        document["signs"] = "OLD"
    document["_cacheRevision"] = "previous"
    identifier = database.chapters.insert_one(document).inserted_id
    before = database.chapters.find_one()
    reports = list(maintain(database, "chapters", repair=reviewed_digest))
    assert reports[1:] == [
        {"id": identifier, "blockedBy": "DataError"},
        {"scanned": 1, "blocked": 1},
    ]
    assert database.chapters.find_one() == before


def test_module_help_lists_repair_options(monkeypatch: pytest.MonkeyPatch) -> None:
    output = StringIO()
    monkeypatch.setattr(sys, "stdout", output)
    monkeypatch.setattr(sys, "argv", ["sign_streams", "--help"])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(sign_streams.__file__, run_name="__main__")
    assert exit_info.value.code == 0
    help_text = output.getvalue()
    assert "{fragments,chapters}" in help_text
    assert "--repair REVIEWED_SIGN_LIST_SHA256" in help_text
    assert "--batch-size" in help_text
