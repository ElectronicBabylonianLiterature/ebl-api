"""Compile ATF search syntax into a flat program over sign positions."""

from dataclasses import dataclass, field
from typing import Mapping, NamedTuple, Sequence

from ebl.errors import DataError
from ebl.transliteration.domain.atf_parsers.lark_parser import parse_line
from ebl.transliteration.domain.search_syntax import Choice, segments
from ebl.transliteration.domain.atf_parsers.lark_parser_errors import PARSE_ERRORS
from ebl.transliteration.domain.tokens import (
    NullSignsCollectingVisitor,
    SignsCollectingVisitor,
)


class Step(NamedTuple):
    op: str
    text: str = ""

    @property
    def is_variant(self) -> bool:
        return "/" in self.text and any(
            "/" in part for part in self.text.split("|")[::2]
        )


LinePattern = tuple[Step, ...]


def mapped_sign_lines(stream: str, count: int) -> list[str]:
    return stream.split("\n", count)[:count]


def literal_line(text: str) -> LinePattern:
    """Repository callers can supply a line of already standardized signs."""
    return tuple(Step("sign", token) for token in text.split(" ") if token)


def as_pattern(line: Sequence[Step] | Sequence[str] | str) -> LinePattern:
    if isinstance(line, str):
        return literal_line(line)
    return tuple(
        Step("sign", token) if isinstance(token, str) else token for token in line
    )


def _literal(text: str, visitor: SignsCollectingVisitor) -> LinePattern:
    text = text.strip(" -.\t")
    if not text:
        return ()
    visitor.reset()
    try:
        parse_line(f"1. {text}").accept(visitor)
    except PARSE_ERRORS as exc:
        raise DataError("Invalid transliteration query.") from exc
    return tuple(Step("sign", sign) for sign in visitor.result_string)


def _compile_choice(
    choice: Choice,
    visitor: SignsCollectingVisitor,
    readings: Mapping[str, Step] | None,
) -> LinePattern:
    result = [Step("begin")]
    for i, branch in enumerate(choice.branches):
        if i:
            result.append(Step("or"))
        steps = _compile_line(branch, visitor, readings=readings, in_choice=True)
        if not steps:
            raise DataError("Empty sign alternative.")
        result.extend(steps)
    result.append(Step("end"))
    return tuple(result)


def _compile_line(
    text: str,
    visitor: SignsCollectingVisitor,
    *,
    readings: Mapping[str, Step] | None = None,
    in_choice: bool = False,
) -> LinePattern:
    def literal(value: str) -> LinePattern:
        if readings:
            words = value.strip(" -.\t").split(" ")
            if all(word in readings for word in words):
                return tuple(readings[word] for word in words)
        return _literal(value, visitor)

    result: list[Step] = []
    for part in segments(text, in_choice):
        if isinstance(part, Choice):
            result.extend(_compile_choice(part, visitor, readings))
        elif part in ("?", "*"):
            result.append(Step("any" if part == "?" else "plus"))
        else:
            result.extend(literal(part))
    return tuple(result)


def _accepts(token: str, sign: str) -> bool:
    return f"/{sign}/" in f"/{token}/" or f"|{sign}/" in f"{token}/"


def matches_line(program: LinePattern, line: str) -> bool:
    """Track possible next positions. Alternative branches share their start."""
    tokens = [token for token in line.split(" ") if token]
    if not tokens or not program:
        return False
    positions = set(range(len(tokens)))
    start: set[int] = set()
    union: set[int] = set()
    for step in program:
        if step.op == "begin":
            start, union = positions, set()
        elif step.op == "or":
            union.update(positions)
            positions = start
        elif step.op == "end":
            positions = union | positions
        elif step.is_variant:
            positions = set()
        elif step.op == "plus":
            positions = set(
                range(min(positions, default=len(tokens)) + 1, len(tokens) + 1)
            )
        else:
            positions = {
                pos + 1
                for pos in positions
                if pos < len(tokens)
                and (step.op == "any" or _accepts(tokens[pos], step.text))
            }
    return bool(positions)


@dataclass(frozen=True)
class TransliterationQuery:
    string: str
    visitor: SignsCollectingVisitor = field(compare=False, repr=False)
    readings: Mapping[str, Step] = field(
        default_factory=dict, compare=False, repr=False
    )
    lines: tuple[LinePattern, ...] = field(init=False)

    def __post_init__(self) -> None:
        text = self.string.strip(" -.\n\r\t")
        object.__setattr__(self, "string", text)
        object.__setattr__(
            self,
            "lines",
            tuple(
                _compile_line(line, self.visitor, readings=self.readings)
                for line in text.splitlines()
                if line.strip()
            ),
        )

    def is_empty(self) -> bool:
        return not self.lines

    def match(
        self, transliteration: str, *, line_count: int | None = None
    ) -> Sequence[tuple[int, int]]:
        if not self.lines:
            return []
        rows = (
            transliteration.split("\n")
            if line_count is None
            else mapped_sign_lines(transliteration, line_count)
        )
        size = len(self.lines)
        result: list[tuple[int, int]] = []
        for start in range(len(rows) - size + 1):
            if all(
                matches_line(pattern, rows[start + offset])
                for offset, pattern in enumerate(self.lines)
            ):
                end = start + size - 1
                if result and result[-1][1] >= start:
                    result[-1] = (result[-1][0], end)
                else:
                    result.append((start, end))
        return result


class TransliterationQueryEmpty(TransliterationQuery):
    def __init__(self) -> None:
        super().__init__("", NullSignsCollectingVisitor())
