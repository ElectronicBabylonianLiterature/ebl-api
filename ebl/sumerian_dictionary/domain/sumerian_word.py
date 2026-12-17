from typing import Optional, Sequence

import attr

from ebl.sumerian_dictionary.domain.sumerian_word_links import (
    Alias,
    CompoundLink,
    CrossReference,
    WordLink,
)
from ebl.sumerian_dictionary.domain.sumerian_word_marks import (
    AttingerNote,
    HeadwordMark,
    NoteCall,
    PartNoteCall,
)
from ebl.sumerian_dictionary.domain.sumerian_word_meanings import Division, Work
from ebl.sumerian_dictionary.domain.sumerian_word_renderings import (
    AttingerVariantRendering,
    Epsd2BaseRendering,
    Rendering,
    SignedRendering,
)


@attr.s(frozen=True, auto_attribs=True)
class AttingerSense:
    meaning: str
    lang: str
    entry_id: str


@attr.s(frozen=True, auto_attribs=True)
class Epsd2Sense:
    num: str
    meaning: str
    lang: str


@attr.s(frozen=True, auto_attribs=True)
class AttingerForm:
    spelling: str
    non_standard: bool
    attestations: str = ""
    heading: str = ""
    form: str = ""
    note_calls: Sequence[PartNoteCall] = ()


@attr.s(frozen=True, auto_attribs=True)
class FormTagCode:
    code: str
    meaning: str = ""
    label: str = ""


@attr.s(frozen=True, auto_attribs=True)
class FormTag:
    form: str
    count: int
    codes: Sequence[FormTagCode]


@attr.s(frozen=True, auto_attribs=True)
class Epsd2Form:
    spelling: str
    count: int
    percent: float
    tags: Sequence[FormTag] = ()


@attr.s(frozen=True, auto_attribs=True)
class EmesalForm:
    form: str
    source: str


@attr.s(frozen=True, auto_attribs=True)
class Citation:
    work: str
    passage: str = ""
    etcsl: str = ""
    composition_id: str = ""


@attr.s(frozen=True, auto_attribs=True)
class AkkadianEquivalent:
    word_id: str
    source: str
    index_numbers: str = ""


@attr.s(frozen=True, auto_attribs=True)
class AttestationPeriod:
    name: str
    epsd2: Sequence[str]
    ebl: bool


@attr.s(frozen=True, auto_attribs=True)
class Attestation:
    count: int = 0
    periods: Sequence[AttestationPeriod] = ()


@attr.s(frozen=True, auto_attribs=True)
class AttingerHeadword:
    text: str
    display: str
    marks: Sequence[HeadwordMark] = ()
    note_calls: Sequence[NoteCall] = ()


@attr.s(frozen=True, auto_attribs=True)
class AttingerSource:
    entry_id: str
    node: str
    letter: str
    depth: int
    part_of_speech: str
    headword: AttingerHeadword


@attr.s(frozen=True, auto_attribs=True)
class Epsd2Source:
    oid: str
    headword: str
    builds: Sequence[str] = ()


@attr.s(frozen=True, auto_attribs=True)
class Sources:
    attinger: Optional[AttingerSource] = None
    epsd2: Optional[Epsd2Source] = None


@attr.s(frozen=True, auto_attribs=True)
class Match:
    tier: str
    method: str
    spelling: str
    candidate_count: int
    curated: bool
    curated_oid: str = ""
    curated_status: str = ""
    oid_status: str = ""
    review: Sequence[str] = ()


@attr.s(frozen=True, auto_attribs=True)
class SumerianWord:
    id: str
    citation_form: str
    lemma: Sequence[str]
    homonym: str
    guide_word: str
    pos: str
    attinger_pos: str
    language: str
    uncertain: bool
    stems: Sequence[str]
    determinatives: Sequence[str]
    case_frame: Sequence[str]
    emesal: Sequence[EmesalForm]
    attinger_senses: Sequence[AttingerSense]
    epsd2_senses: Sequence[Epsd2Sense]
    attinger_forms: Sequence[AttingerForm]
    epsd2_forms: Sequence[Epsd2Form]
    attinger_key_renderings: Sequence[SignedRendering]
    attinger_variant_renderings: Sequence[AttingerVariantRendering]
    epsd2_base_renderings: Sequence[Epsd2BaseRendering]
    epsd2_form_renderings: Sequence[Rendering]
    head: Optional[WordLink]
    compounds: Sequence[CompoundLink]
    name_compounds: Sequence[CompoundLink]
    cross_references: Sequence[CrossReference]
    aliases: Sequence[Alias]
    akkadian_equivalents: Sequence[AkkadianEquivalent]
    citations: Sequence[Citation]
    attinger_notes: Sequence[AttingerNote]
    attestation: Attestation
    sources: Sources
    match: Match
    atf: str = ""
    truncated: bool = False
    attinger_verb_class: str = ""
    attinger_meanings: Sequence[Division] = ()
    attinger_works: Sequence[Work] = ()
