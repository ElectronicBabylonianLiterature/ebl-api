import logging

import pytest

from ebl.io.chapter_lines.report import (
    LISTED_ORPHANS,
    BackfillReport,
    VerificationReport,
)


@pytest.mark.parametrize(
    "report,has_problems,is_complete",
    [
        (BackfillReport(), False, True),
        (BackfillReport(vanished=1), False, False),
        (BackfillReport(problems={"a": "b"}), True, False),
        (BackfillReport(failed={"a": "b"}), True, False),
        (BackfillReport(interrupted="down"), True, False),
    ],
)
def test_backfill_report_state(
    report: BackfillReport, has_problems: bool, is_complete: bool
) -> None:
    assert report.has_problems is has_problems
    assert report.is_complete is is_complete


@pytest.mark.parametrize("apply,verb", [(True, "replaced"), (False, "would be")])
def test_backfill_report_log(
    caplog: pytest.LogCaptureFixture, apply: bool, verb: str
) -> None:
    caplog.set_level(logging.INFO)
    BackfillReport(
        chapters=3,
        replaced=1,
        lines=4,
        problems={"c1": "no lines"},
        failed={"c2": "write error"},
        interrupted="down",
    ).log(apply)
    assert f"3 found, 0 already replaced by an earlier run, 1 {verb}" in caplog.text
    assert "run stopped early: down" in caplog.text
    assert "1 cannot be copied and were left alone" in caplog.text
    assert "  c1: no lines" in caplog.text
    assert "1 could not be written" in caplog.text
    assert "  c2: write error" in caplog.text


def test_backfill_report_log_without_problems(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    BackfillReport().log(True)
    assert [record.levelname for record in caplog.records] == ["INFO"]


@pytest.mark.parametrize(
    "report,has_problems",
    [
        (VerificationReport(), False),
        (VerificationReport(mismatched={"a": "b"}), True),
        (VerificationReport(unreadable={"a": "b"}), True),
        (VerificationReport(orphans=["a"]), True),
        (VerificationReport(interrupted="down"), True),
    ],
)
def test_verification_report_has_problems(
    report: VerificationReport, has_problems: bool
) -> None:
    assert report.has_problems is has_problems


def test_verification_report_log_after_apply(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    orphans = [f"orphan {number:02d}" for number in range(LISTED_ORPHANS + 1)]
    VerificationReport(
        chapters=2,
        matching=1,
        mismatched={"c1": "line 0 differs"},
        unreadable={"c2": "no lines"},
        orphans=orphans,
        interrupted="down",
    ).log(True)
    assert "2 chapters, 1 with chapter_lines equal" in caplog.text
    assert "stopped early: down" in caplog.text
    assert "1 differ from their embedded lines" in caplog.text
    assert "  c1: line 0 differs" in caplog.text
    assert "1 cannot be verified" in caplog.text
    assert f"line documents of {LISTED_ORPHANS + 1} chapters" in caplog.text
    assert orphans[LISTED_ORPHANS - 1] in caplog.text
    assert orphans[LISTED_ORPHANS] not in caplog.text


def test_verification_report_log_dry_run(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    VerificationReport(chapters=1, mismatched={"c1": "differs"}).log(False)
    assert "1 chapters differ; an --apply run replaces them" in caplog.text
    assert "c1: differs" not in caplog.text
    assert all(record.levelname == "INFO" for record in caplog.records)


def test_verification_report_log_dry_run_without_differences(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    VerificationReport(chapters=1, matching=1).log(False)
    assert len(caplog.records) == 1
