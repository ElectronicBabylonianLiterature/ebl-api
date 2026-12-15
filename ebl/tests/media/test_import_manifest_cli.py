import json
import os
import runpy
import sys
from pathlib import Path

import pytest
from pymongo import MongoClient
from pymongo.database import Database

from ebl.io.media.import_manifest import Connection, default_client, main
from ebl.tests.media.manifest_cli_helpers import (
    ITEM,
    BorrowedClient,
    arguments,
    report_lines,
    seed,
    write_manifest,
)


@pytest.fixture
def uri(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TEST_MONGODB_URI", "mongodb://unused")


def no_client(_: str) -> Connection:
    raise AssertionError("must not connect")


def test_dry_run_reports_each_item(
    tmp_path: Path, database: Database, uri: None, capsys: pytest.CaptureFixture[str]
) -> None:
    seed(database)
    manifest = write_manifest(tmp_path)

    code = main(
        arguments("dry-run", tmp_path, manifest), lambda _: BorrowedClient(database)
    )

    result = json.loads(capsys.readouterr().out)
    assert code == 0
    assert result["counts"] == {"would-create": 1}
    assert [line["outcome"] for line in report_lines(result["report"])] == [
        "would-create"
    ]
    assert Path(result["report"]).parent == tmp_path


def test_dry_run_flags_blocked_items(
    tmp_path: Path, database: Database, uri: None, capsys: pytest.CaptureFixture[str]
) -> None:
    manifest = write_manifest(tmp_path)
    code = main(
        arguments("dry-run", tmp_path, manifest), lambda _: BorrowedClient(database)
    )
    assert code == 2
    assert json.loads(capsys.readouterr().out)["counts"] == {"blocked": 1}


def test_each_run_writes_a_new_report(
    tmp_path: Path, database: Database, uri: None, capsys: pytest.CaptureFixture[str]
) -> None:
    seed(database)
    manifest = write_manifest(tmp_path)
    reports = []
    for _ in range(2):
        main(
            arguments("dry-run", tmp_path, manifest),
            lambda _: BorrowedClient(database),
        )
        reports.append(json.loads(capsys.readouterr().out)["report"])
    assert reports[0] != reports[1]
    assert all(Path(report).exists() for report in reports)


@pytest.mark.parametrize("target", ["manifest", "image", "hardlink", "report"])
def test_existing_files_are_never_used_as_reports(
    tmp_path: Path, uri: None, capsys: pytest.CaptureFixture[str], target: str
) -> None:
    manifest = write_manifest(tmp_path)
    image = tmp_path / str(ITEM["file"])
    paths = {
        "manifest": manifest,
        "image": image,
        "hardlink": tmp_path / "alias.json",
        "report": tmp_path / "previous.jsonl",
    }
    os.link(manifest, paths["hardlink"])
    paths["report"].write_text("earlier run\n", "utf-8")
    before = {path: path.read_bytes() for path in (manifest, image, paths["report"])}

    code = main(
        arguments("dry-run", tmp_path, manifest, "--report", str(paths[target])),
        no_client,
    )

    assert code == 1
    assert "already exists" in capsys.readouterr().err
    assert {path: path.read_bytes() for path in before} == before


def test_apply_needs_the_database_confirmed(
    tmp_path: Path, uri: None, capsys: pytest.CaptureFixture[str]
) -> None:
    manifest = write_manifest(tmp_path)
    command = arguments("apply", tmp_path, manifest, "--confirm-database", "ebl")
    assert main(command, no_client) == 1
    assert "--confirm-database" in capsys.readouterr().err


def test_missing_uri_is_reported(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("TEST_MONGODB_URI", raising=False)
    manifest = write_manifest(tmp_path)
    assert main(arguments("dry-run", tmp_path, manifest), no_client) == 1
    assert "environment variable is unset" in capsys.readouterr().err


def test_malformed_manifest_is_reported(
    tmp_path: Path, uri: None, capsys: pytest.CaptureFixture[str]
) -> None:
    manifest = write_manifest(tmp_path, [{**ITEM, "authorizedScopes": []}])
    assert main(arguments("dry-run", tmp_path, manifest), no_client) == 1
    assert "authorizedScopes must not be empty" in capsys.readouterr().err


def test_reconcile_without_orphans_reports_none(
    tmp_path: Path, database: Database, uri: None, capsys: pytest.CaptureFixture[str]
) -> None:
    manifest = write_manifest(tmp_path)
    code = main(
        arguments("reconcile", tmp_path, manifest), lambda _: BorrowedClient(database)
    )
    result = json.loads(capsys.readouterr().out)
    assert code == 0
    assert result["counts"] == {"orphaned": 0}
    assert report_lines(result["report"]) == []


def test_default_client_is_a_lazy_mongo_client() -> None:
    client = default_client("mongodb://localhost:1")
    assert isinstance(client, MongoClient)
    client.close()


def test_module_runs_as_a_script(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["import_manifest", "--help"])
    monkeypatch.delitem(sys.modules, "ebl.io.media.import_manifest", raising=False)
    with pytest.raises(SystemExit) as raised:
        runpy.run_module("ebl.io.media.import_manifest", run_name="__main__")
    assert raised.value.code == 0
