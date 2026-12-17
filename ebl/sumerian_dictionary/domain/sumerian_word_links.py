from typing import Optional, Sequence

import attr

from ebl.sumerian_dictionary.domain.sumerian_word_meanings import Division
from ebl.sumerian_dictionary.domain.sumerian_word_renderings import PrintedRendering


@attr.s(frozen=True, auto_attribs=True)
class WordLink:
    id: str
    citation_form: str
    homonym: str = ""
    guide_word: str = ""


@attr.s(frozen=True, auto_attribs=True)
class CompoundLink:
    id: str
    citation_form: str
    homonym: str = ""
    guide_word: str = ""
    rendering: Optional[PrintedRendering] = None
    meanings: Sequence[Division] = ()


@attr.s(frozen=True, auto_attribs=True)
class CrossReference:
    relation: str
    target: str
    method: str
    targets: Sequence[WordLink] = ()
    name_targets: Sequence[WordLink] = ()
    ambiguous: bool = False


@attr.s(frozen=True, auto_attribs=True)
class Alias:
    form: str
    relation: str
    entry_id: str
    method: str
    source: str
    meanings: Sequence[str] = ()
    uncertain: bool = False
    rendering: Optional[PrintedRendering] = None
