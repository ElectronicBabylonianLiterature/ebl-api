from ebl.errors import DataError, NotFoundError
from ebl.transliteration.domain.sign import Sign, SignName
from ebl.transliteration.application.reading_lexicon import compile_readings
from ebl.transliteration.application.sign_repository import SignRepository
from ebl.transliteration.domain.transliteration_query import (
    TransliterationQuery,
    TransliterationQueryEmpty,
)
from ebl.transliteration.application.signs_visitor import SignsVisitor


MAX_QUERY_BYTES = 4096
MAX_QUERY_LINES = 32
MAX_QUERY_STEPS = 128


class _UnresolvedSigns:
    def search(self, reading: str, sub_index: int | None) -> None:
        return None

    def find(self, name: SignName) -> Sign:
        raise NotFoundError()


def _check_steps(query: TransliterationQuery) -> None:
    if sum(map(len, query.lines)) > MAX_QUERY_STEPS:
        raise DataError(f"Transliteration exceeds {MAX_QUERY_STEPS} search steps.")


def _preflight(string: str) -> None:
    if len(string) <= MAX_QUERY_STEPS:
        return
    words = string.replace("-", " ").split()
    if (
        "|" not in string and string.count("*") + string.count("?") > MAX_QUERY_STEPS
    ) or (len(words) > MAX_QUERY_STEPS and all(word.isalpha() for word in words)):
        raise DataError(f"Transliteration exceeds {MAX_QUERY_STEPS} search steps.")
    _check_steps(TransliterationQuery(string, SignsVisitor(_UnresolvedSigns())))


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
        if not isinstance(string, str):
            raise DataError("transliteration must be a single string")
        if len(string.encode("utf-8")) > MAX_QUERY_BYTES:
            raise DataError(f"Transliteration cannot exceed {MAX_QUERY_BYTES} bytes.")
        if sum(bool(line.strip()) for line in string.splitlines()) > MAX_QUERY_LINES:
            raise DataError(f"Transliteration cannot exceed {MAX_QUERY_LINES} lines.")
        _preflight(string)
        query = TransliterationQuery(
            string=string,
            visitor=SignsVisitor(self._sign_repository),
            readings=(
                compile_readings(self._sign_repository, string)
                if self._use_lexicon
                else {}
            ),
        )
        _check_steps(query)
        return query
