from typing import Sequence

import attr

from ebl.sumerian_dictionary.domain.sumerian_word_marks import (
    HeadwordMark,
    MarkedText,
    NoteCall,
    PartMark,
    PartNoteCall,
)


@attr.s(frozen=True, auto_attribs=True)
class Sense:
    number: int
    qualifier: str
    gloss: str
    quoted: bool
    context: str
    separator: str
    english: str
    note_calls: Sequence[PartNoteCall] = ()
    marks: Sequence[PartMark] = ()


@attr.s(frozen=True, auto_attribs=True)
class TreeAttestation:
    context: str
    work: str
    passage: str
    comment: str
    separator: str
    edition: str
    etcsl: str = ""
    composition_id: str = ""
    abbreviation_id: str = ""
    note_calls: Sequence[PartNoteCall] = ()
    marks: Sequence[PartMark] = ()


@attr.s(frozen=True, auto_attribs=True)
class SenseGroup:
    senses: Sequence[Sense]
    attestations: Sequence[TreeAttestation] = ()


@attr.s(frozen=True, auto_attribs=True)
class Division:
    division: str
    label: str
    groups: Sequence[SenseGroup]
    note_calls: Sequence[NoteCall] = ()
    marks: Sequence[HeadwordMark] = ()


@attr.s(frozen=True, auto_attribs=True)
class Work:
    work: str
    title: str
    references: MarkedText
    composition_id: str = ""
    abbreviation_id: str = ""
    etcsl: str = ""
