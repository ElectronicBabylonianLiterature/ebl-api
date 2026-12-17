from marshmallow import fields, validate

from ebl.sumerian_dictionary.domain.sumerian_word_renderings import (
    AttingerVariantRendering,
    Epsd2BaseRendering,
    PrintedRendering,
    RenderedPart,
    Rendering,
    SignCandidate,
    SignedRendering,
    SignListNumber,
    SignPosition,
    UnrenderedToken,
)
from ebl.sumerian_dictionary.infrastructure.sumerian_schema_base import (
    OPTIONAL_SIGN_LISTS,
    SIGN_LISTS,
    SIGN_NUMBER_LISTS,
    SIGN_POSITION_KINDS,
    UNRENDERED_REASONS,
    AttrsSchema,
)
from ebl.sumerian_dictionary.infrastructure.sumerian_word_mark_schemas import (
    nested_list,
)


def _strings(data_key: str = "") -> fields.List:
    return fields.List(fields.String(), data_key=data_key or None, load_default=list)


class SignListNumberSchema(AttrsSchema):
    model = SignListNumber

    list_name = fields.String(
        required=True, data_key="list", validate=validate.OneOf(SIGN_NUMBER_LISTS)
    )
    number = fields.String(required=True)


class SignCandidateSchema(AttrsSchema):
    model = SignCandidate

    name = fields.String(required=True)
    utf8 = fields.String(required=True)
    sign_list = fields.String(
        required=True, data_key="signList", validate=validate.OneOf(SIGN_LISTS)
    )
    character_list = fields.String(
        data_key="characterList",
        load_default="",
        validate=validate.OneOf(OPTIONAL_SIGN_LISTS),
    )
    known_wrong_character = fields.Boolean(
        data_key="knownWrongCharacter", load_default=False
    )
    form_of = _strings("formOf")
    list_number = fields.Nested(
        SignListNumberSchema, data_key="listNumber", allow_none=True, load_default=None
    )


class SignPositionSchema(AttrsSchema):
    model = SignPosition

    reading = fields.String(required=True)
    kind = fields.String(required=True, validate=validate.OneOf(SIGN_POSITION_KINDS))
    candidates = nested_list(SignCandidateSchema)
    determinative = fields.Boolean(load_default=False)
    gloss = fields.Boolean(load_default=False)
    optional = fields.Boolean(load_default=False)
    printed = fields.String(load_default="")


class UnrenderedTokenSchema(AttrsSchema):
    model = UnrenderedToken

    token = fields.String(required=True)
    reason = fields.String(required=True, validate=validate.OneOf(UNRENDERED_REASONS))


class _RenderingFieldsSchema(AttrsSchema):
    spelling = fields.String(required=True)
    cuneiform = fields.List(fields.String(), required=True)
    complete = fields.Boolean(required=True)
    sign_lists = _strings("signLists")
    unrendered = nested_list(UnrenderedTokenSchema)
    known_wrong_characters = _strings("knownWrongCharacters")


class RenderingSchema(_RenderingFieldsSchema):
    model = Rendering


class _SignedRenderingFieldsSchema(_RenderingFieldsSchema):
    signs = fields.List(fields.Nested(SignPositionSchema), required=True)


class SignedRenderingSchema(_SignedRenderingFieldsSchema):
    model = SignedRendering


class AttingerVariantRenderingSchema(_SignedRenderingFieldsSchema):
    model = AttingerVariantRendering

    printed = fields.String(load_default="")


class Epsd2BaseRenderingSchema(_SignedRenderingFieldsSchema):
    model = Epsd2BaseRendering

    doubtful = fields.Boolean(load_default=False)


class RenderedPartSchema(AttrsSchema):
    model = RenderedPart

    text = fields.String(required=True)
    cuneiform = _strings()


class PrintedRenderingSchema(_RenderingFieldsSchema):
    model = PrintedRendering

    parts = fields.List(fields.Nested(RenderedPartSchema), required=True)
