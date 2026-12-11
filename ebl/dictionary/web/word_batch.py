from typing import cast

import falcon
from marshmallow import Schema, fields
from marshmallow.validate import Length

from ebl.dictionary.application.dictionary_service import Dictionary
from ebl.marshmallowschema import validate
from ebl.users.domain.user import User
from ebl.users.web.require_scope import require_scope


class WordBatchSchema(Schema):
    ids = fields.List(
        fields.String(validate=Length(min=1, max=1024)),
        required=True,
        validate=Length(max=200),
    )


class ProperNounCorrectionSchema(Schema):
    word_id = fields.String(required=True, data_key="id", validate=Length(min=1))
    expected_lemma = fields.String(
        required=True, data_key="expectedLemma", validate=Length(min=1)
    )
    lemma = fields.String(required=True, validate=Length(min=1, max=1024))


class WordBatchResource:
    def __init__(self, dictionary: Dictionary) -> None:
        self._dictionary = dictionary

    @validate(WordBatchSchema())
    def on_post(self, req: falcon.Request, resp: falcon.Response) -> None:
        data = cast(dict[str, list[str]], WordBatchSchema().load(req.media))
        resp.media = self._dictionary.find_many(data["ids"])


class ProperNounCorrectionResource:
    def __init__(self, dictionary: Dictionary) -> None:
        self._dictionary = dictionary

    @falcon.before(require_scope, "write:words")
    @validate(ProperNounCorrectionSchema())
    def on_post(self, req: falcon.Request, resp: falcon.Response) -> None:
        data = cast(dict[str, str], ProperNounCorrectionSchema().load(req.media))
        user = cast(User, req.context["user"])
        resp.media = self._dictionary.correct_proper_noun(
            data["word_id"], data["expected_lemma"], data["lemma"], user
        )
