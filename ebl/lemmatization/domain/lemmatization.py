from enum import Enum, auto
from typing import Optional, Sequence

import attr

from ebl.dictionary.domain.word import WordId

Lemma = Sequence[WordId]


class LemmatizationError(Exception):
    def __init__(self, message="Invalid lemmatization"):
        super().__init__(message)


class ProvenanceSource(Enum):
    MACHINE = auto()
    MACHINE_REVIEWED = auto()


UNREVIEWED_MACHINE_SOURCE = ProvenanceSource.MACHINE.name


@attr.s(auto_attribs=True, frozen=True)
class LemmaProvenance:
    """Marks a lemma set by a program.

    A lemma without provenance is manual, so nothing is stored for one.
    """

    source: ProvenanceSource
    run: Optional[str] = None
    confidence: Optional[float] = None


def resolve_provenance(
    old_lemma: Lemma,
    old_provenance: Optional[LemmaProvenance],
    new_lemma: Lemma,
    requested: Optional[LemmaProvenance] = None,
) -> Optional[LemmaProvenance]:
    if not new_lemma:
        return None
    is_unchanged = tuple(new_lemma) == tuple(old_lemma)
    if requested is None:
        return old_provenance if is_unchanged else None
    if is_unchanged and old_provenance is not None and requested.run is None:
        return attr.evolve(requested, run=old_provenance.run)
    return requested


@attr.s(auto_attribs=True, frozen=True)
class LemmatizationToken:
    value: str
    unique_lemma: Optional[Lemma] = None
    lemma_provenance: Optional[LemmaProvenance] = None


@attr.s(auto_attribs=True, frozen=True)
class Lemmatization:
    tokens: Sequence[Sequence[LemmatizationToken]] = ()
