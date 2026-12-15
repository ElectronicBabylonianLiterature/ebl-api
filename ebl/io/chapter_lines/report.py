import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional

logger = logging.getLogger(__name__)

LISTED_ORPHANS = 20


def log_problems(label: str, problems: Mapping[str, str]) -> None:
    if problems:
        logger.error("chapters: %d %s", len(problems), label)
        for chapter, message in problems.items():
            logger.error("  %s: %s", chapter, message)


@dataclass
class BackfillReport:
    chapters: int = 0
    already_done: int = 0
    replaced: int = 0
    lines: int = 0
    vanished: int = 0
    problems: Dict[str, str] = field(default_factory=dict)
    failed: Dict[str, str] = field(default_factory=dict)
    interrupted: Optional[str] = None

    @property
    def has_problems(self) -> bool:
        return bool(self.problems or self.failed or self.interrupted)

    @property
    def is_complete(self) -> bool:
        return not self.has_problems and not self.vanished

    def log(self, apply: bool) -> None:
        logger.info(
            "chapters: %d found, %d already replaced by an earlier run, "
            "%d %s with %d line documents, %d deleted during the run",
            self.chapters,
            self.already_done,
            self.replaced,
            "replaced" if apply else "would be replaced",
            self.lines,
            self.vanished,
        )
        if self.interrupted:
            logger.error("chapters: run stopped early: %s", self.interrupted)
        log_problems("cannot be copied and were left alone", self.problems)
        log_problems("could not be written", self.failed)


@dataclass
class VerificationReport:
    chapters: int = 0
    matching: int = 0
    mismatched: Dict[str, str] = field(default_factory=dict)
    mismatched_ids: List[Any] = field(default_factory=list)
    unreadable: Dict[str, str] = field(default_factory=dict)
    orphans: List[str] = field(default_factory=list)
    interrupted: Optional[str] = None

    @property
    def has_problems(self) -> bool:
        return bool(
            self.mismatched or self.unreadable or self.orphans or self.interrupted
        )

    def log(self, apply: bool) -> None:
        logger.info(
            "verification: %d chapters, %d with chapter_lines equal to their "
            "embedded lines, %d different, %d orphaned line groups",
            self.chapters,
            self.matching,
            len(self.mismatched),
            len(self.orphans),
        )
        if self.interrupted:
            logger.error("verification: stopped early: %s", self.interrupted)
        if apply:
            log_problems("differ from their embedded lines", self.mismatched)
        elif self.mismatched:
            logger.info(
                "verification: %d chapters differ; an --apply run replaces them",
                len(self.mismatched),
            )
        log_problems("cannot be verified", self.unreadable)
        if self.orphans:
            logger.error(
                "verification: line documents of %d chapters that do not exist, "
                "for example:",
                len(self.orphans),
            )
            for orphan in self.orphans[:LISTED_ORPHANS]:
                logger.error("  %s", orphan)
