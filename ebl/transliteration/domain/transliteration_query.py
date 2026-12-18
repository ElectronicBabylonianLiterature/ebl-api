"""Compile ATF search syntax into a flat program over sign positions."""

from dataclasses import dataclass, field
from typing import Mapping, NamedTuple, Sequence

from ebl.errors import DataError
from ebl.transliteration.domain.atf import Joiner
from ebl.transliteration.domain.atf_parsers.lark_parser import (
    parse_compound_grapheme,
    parse_line,
)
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


_COMPOUND_PREFIXES = {joiner.value for joiner in Joiner} | set(" \t–/({}[<⸢⌈")


def _compound_end(text: str, opening: int, start: int) -> int | None:
    if opening > start and text[opening - 1] not in _COMPOUND_PREFIXES:
        return None
    closing = text.find("|", opening + 1)
    if closing <= opening + 1:
        return None
    try:
        end = closing + 1
        parse_compound_grapheme(text[opening:end])
    except PARSE_ERRORS:
        return None
    return closing + 1


def _choice_branches(inner: str) -> list[str]:
    branches = []
    start = cursor = 0
    while (pipe := inner.find("|", cursor)) >= 0:
        end = _compound_end(inner, pipe, start)
        if (
            end is not None
            and inner[pipe:end].strip("|").isalnum()
            and inner[start:pipe].strip()
            and inner[end:].strip()
        ):
            end = None
        if end is not None:
            cursor = end
        else:
            branches.append(inner[start:pipe])
            start = cursor = pipe + 1
    return [*branches, inner[start:]]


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
    start = cursor = 0
    while cursor < len(text):
        char = text[cursor]
        if char == "|":
            end = _compound_end(text, cursor, start)
            if end is not None:
                cursor = end
                continue
        if char == "[":
            closing = text.find("]", cursor + 1)
            first = cursor + 1
            inner = text[first:closing] if closing >= 0 else ""
            branches = _choice_branches(inner)
            if len(branches) > 1:
                if in_choice or "[" in inner:
                    raise DataError("Nested sign alternatives are not supported.")
                result.extend(literal(text[start:cursor]))
                result.append(Step("begin"))
                for i, branch in enumerate(branches):
                    if i:
                        result.append(Step("or"))
                    steps = _compile_line(
                        branch, visitor, readings=readings, in_choice=True
                    )
                    if not steps:
                        raise DataError("Empty sign alternative.")
                    result.extend(steps)
                result.append(Step("end"))
                cursor = start = closing + 1
                continue
        if char in ("?", "*"):
            result.extend(literal(text[start:cursor]))
            result.append(Step("any" if char == "?" else "plus"))
            start = cursor + 1
        cursor += 1
    result.extend(literal(text[start:]))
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

    def match(self, transliteration: str) -> Sequence[tuple[int, int]]:
        if not self.lines:
            return []
        rows = transliteration.split("\n")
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
