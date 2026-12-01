from falcon import Request, Response

from ebl.errors import DataError
from ebl.signs.infrastructure.mongo_sign_repository import SignDtoSchema
from ebl.transliteration.application.sign_repository import SignRepository
from ebl.transliteration.domain.sign import SignName
from ebl.transliteration.domain.atf_parsers.lark_parser_errors import (
    LINE_PARSE_ERRORS,
)


class SignsResource:
    def __init__(self, signs: SignRepository) -> None:
        self._signs = signs

    def on_get(self, _request: Request, response: Response, sign_name: str) -> None:
        response.media = SignDtoSchema().dump(self._signs.find(SignName(sign_name)))


class SignsListResource:
    def __init__(self, signs: SignRepository):
        self.sign_repository = signs

    def on_get(self, req, resp):
        resp.media = self.sign_repository.list_all_signs()


class SignsOrderResource:
    def __init__(self, signs: SignRepository):
        self.sign_repository = signs

    def on_get(self, req, resp, sign_name, sort_era):
        resp.media = self.sign_repository.find_signs_by_order(sign_name, sort_era)


class TransliterationResource:
    def __init__(self, signs: SignRepository):
        self.sign_repository = signs

    def on_get(self, req, resp, line):
        try:
            resp.media = self.sign_repository.get_unicode_from_atf(line)
        except LINE_PARSE_ERRORS as error:
            raise DataError(f'Invalid transliteration: "{line}"') from error
