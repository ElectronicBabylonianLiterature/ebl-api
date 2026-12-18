from typing import Optional, Sequence

import attr


@attr.s(frozen=True, auto_attribs=True)
class SignListNumber:
    list_name: str
    number: str


@attr.s(frozen=True, auto_attribs=True)
class SignCandidate:
    name: str
    utf8: str
    sign_list: str
    character_list: str = ""
    known_wrong_character: bool = False
    form_of: Sequence[str] = ()
    list_number: Optional[SignListNumber] = None


@attr.s(frozen=True, auto_attribs=True)
class SignPosition:
    reading: str
    kind: str
    candidates: Sequence[SignCandidate] = ()
    determinative: bool = False
    gloss: bool = False
    optional: bool = False
    printed: str = ""


@attr.s(frozen=True, auto_attribs=True)
class UnrenderedToken:
    token: str
    reason: str


@attr.s(frozen=True, auto_attribs=True)
class Rendering:
    spelling: str
    cuneiform: Sequence[str]
    complete: bool
    sign_lists: Sequence[str] = ()
    unrendered: Sequence[UnrenderedToken] = ()
    known_wrong_characters: Sequence[str] = ()


@attr.s(frozen=True, auto_attribs=True)
class SignedRendering:
    spelling: str
    cuneiform: Sequence[str]
    complete: bool
    signs: Sequence[SignPosition]
    sign_lists: Sequence[str] = ()
    unrendered: Sequence[UnrenderedToken] = ()
    known_wrong_characters: Sequence[str] = ()


@attr.s(frozen=True, auto_attribs=True)
class AttingerVariantRendering:
    spelling: str
    cuneiform: Sequence[str]
    complete: bool
    signs: Sequence[SignPosition]
    printed: str = ""
    sign_lists: Sequence[str] = ()
    unrendered: Sequence[UnrenderedToken] = ()
    known_wrong_characters: Sequence[str] = ()


@attr.s(frozen=True, auto_attribs=True)
class Epsd2BaseRendering:
    spelling: str
    cuneiform: Sequence[str]
    complete: bool
    signs: Sequence[SignPosition]
    doubtful: bool = False
    sign_lists: Sequence[str] = ()
    unrendered: Sequence[UnrenderedToken] = ()
    known_wrong_characters: Sequence[str] = ()


@attr.s(frozen=True, auto_attribs=True)
class RenderedPart:
    text: str
    cuneiform: Sequence[str] = ()


@attr.s(frozen=True, auto_attribs=True)
class PrintedRendering:
    spelling: str
    cuneiform: Sequence[str]
    complete: bool
    parts: Sequence[RenderedPart]
    sign_lists: Sequence[str] = ()
    unrendered: Sequence[UnrenderedToken] = ()
    known_wrong_characters: Sequence[str] = ()
