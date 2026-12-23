from typing import Iterator, NamedTuple

from ebl.errors import DataError
from ebl.transliteration.domain.atf import Joiner
from ebl.transliteration.domain.atf_parsers.lark_parser import parse_compound_grapheme
from ebl.transliteration.domain.atf_parsers.lark_parser_errors import PARSE_ERRORS


_COMPOUND_PREFIXES = {joiner.value for joiner in Joiner} | set(" \t–/({}[<⸢⌈")


def compound_end(text: str, opening: int, start: int) -> int | None:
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
        end = compound_end(inner, pipe, start)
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


class Choice(NamedTuple):
    branches: list[str]
    end: int


def choice_at(text: str, opening: int, in_choice: bool) -> Choice | None:
    closing = text.find("]", opening + 1)
    if closing < 0:
        return None
    inner = text[opening + 1 : closing]
    branches = _choice_branches(inner)
    if len(branches) == 1:
        return None
    if in_choice or "[" in inner:
        raise DataError("Nested sign alternatives are not supported.")
    return Choice(branches, closing + 1)


def segments(text: str, in_choice: bool) -> Iterator[str | Choice]:
    start = cursor = 0
    while cursor < len(text):
        char = text[cursor]
        if char == "|":
            end = compound_end(text, cursor, start)
            if end is not None:
                cursor = end
                continue
        if char == "[" and (choice := choice_at(text, cursor, in_choice)):
            yield text[start:cursor]
            yield choice
            cursor = start = choice.end
            continue
        if char in ("?", "*"):
            yield text[start:cursor]
            yield char
            start = cursor + 1
        cursor += 1
    yield text[start:]
