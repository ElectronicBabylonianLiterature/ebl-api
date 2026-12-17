from typing import Sequence

import attr


@attr.s(frozen=True, auto_attribs=True)
class HeadwordMark:
    start: int
    end: int
    style: str


@attr.s(frozen=True, auto_attribs=True)
class NoteCall:
    offset: int
    number: int


@attr.s(frozen=True, auto_attribs=True)
class PartNoteCall:
    part: str
    offset: int
    number: int


@attr.s(frozen=True, auto_attribs=True)
class PartMark:
    part: str
    start: int
    end: int
    style: str


@attr.s(frozen=True, auto_attribs=True)
class MarkedText:
    text: str
    marks: Sequence[HeadwordMark] = ()


@attr.s(frozen=True, auto_attribs=True)
class AttingerNote:
    id: str
    number: int
    field: str
    text: MarkedText
