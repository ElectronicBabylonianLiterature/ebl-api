from ebl.transliteration.application.reading_lexicon import compile_readings
from ebl.transliteration.application.sign_repository import SignRepository
from ebl.transliteration.domain.transliteration_query import (
    TransliterationQuery,
    TransliterationQueryEmpty,
)
from ebl.transliteration.application.signs_visitor import SignsVisitor


class TransliterationQueryFactory:
    def __init__(
        self, sign_repository: SignRepository, *, use_lexicon: bool = False
    ) -> None:
        self._sign_repository = sign_repository
        self._use_lexicon = use_lexicon

    @staticmethod
    def create_empty() -> TransliterationQuery:
        return TransliterationQueryEmpty()

    def create(self, string: str) -> TransliterationQuery:
        return TransliterationQuery(
            string=string,
            visitor=SignsVisitor(self._sign_repository),
            readings=compile_readings(self._sign_repository, string)
            if self._use_lexicon
            else {},
        )
