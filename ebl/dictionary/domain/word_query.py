from enum import Enum

import attr


class WordSource(Enum):
    CDA = "CDA"
    LAD = "LAD"
    SAD = "SAD"
    DAL = "DAL"
    AFO_REGISTER = "AFO_REGISTER"
    INDEX = "INDEX"
    ORACC = "ORACC"
    EBL = "EBL"


class WordClass(Enum):
    VERB = "V"
    NOUN = "N"
    ADJECTIVE = "AJ"
    ADVERB = "AV"
    OTHER = "OTHER"
    PROPER_NOUN = "PROPER_NOUN"


MAIN_WORD_CLASSES = (
    WordClass.VERB,
    WordClass.NOUN,
    WordClass.ADJECTIVE,
    WordClass.ADVERB,
)
NO_ENDING = "-"
DEFAULT_PAGE_SIZE = 100
MAX_PAGE_SIZE = 200


@attr.s(auto_attribs=True, frozen=True)
class WordQuery:
    word: str = ""
    meaning: str = ""
    root: str = ""
    vowel_classes: tuple[tuple[str, ...], ...] = ()
    pattern: str = ""
    ending: str = ""
    word_classes: frozenset[WordClass] = frozenset(WordClass) - {WordClass.PROPER_NOUN}
    sources: frozenset[WordSource] = frozenset(WordSource)
    offset: int = 0
    limit: int = DEFAULT_PAGE_SIZE

    @property
    def includes_proper_nouns(self) -> bool:
        return WordClass.PROPER_NOUN in self.word_classes

    @property
    def common_word_classes(self) -> frozenset[WordClass]:
        return self.word_classes - {WordClass.PROPER_NOUN}
