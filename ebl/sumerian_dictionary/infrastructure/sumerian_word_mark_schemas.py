from typing import Sequence, Type

from marshmallow import fields, validate

from ebl.sumerian_dictionary.domain.sumerian_word_marks import (
    AttingerNote,
    HeadwordMark,
    MarkedText,
    NoteCall,
    PartMark,
    PartNoteCall,
)
from ebl.sumerian_dictionary.infrastructure.sumerian_schema_base import (
    NOTE_FIELDS,
    AttrsSchema,
)


class HeadwordMarkSchema(AttrsSchema):
    model = HeadwordMark

    start = fields.Integer(required=True)
    end = fields.Integer(required=True)
    style = fields.String(required=True)


class NoteCallSchema(AttrsSchema):
    model = NoteCall

    offset = fields.Integer(required=True)
    number = fields.Integer(required=True)


def _part(parts: Sequence[str]) -> fields.String:
    return fields.String(required=True, validate=validate.OneOf(parts))


def part_note_call_schema(parts: Sequence[str]) -> Type[AttrsSchema]:
    class PartNoteCallSchema(AttrsSchema):
        model = PartNoteCall

        part = _part(parts)
        offset = fields.Integer(required=True)
        number = fields.Integer(required=True)

    return PartNoteCallSchema


def part_mark_schema(parts: Sequence[str]) -> Type[AttrsSchema]:
    class PartMarkSchema(AttrsSchema):
        model = PartMark

        part = _part(parts)
        start = fields.Integer(required=True)
        end = fields.Integer(required=True)
        style = fields.String(required=True)

    return PartMarkSchema


def nested_list(schema: Type[AttrsSchema], data_key: str = "") -> fields.List:
    return fields.List(
        fields.Nested(schema), data_key=data_key or None, load_default=list
    )


class MarkedTextSchema(AttrsSchema):
    model = MarkedText

    text = fields.String(required=True)
    marks = nested_list(HeadwordMarkSchema)


class AttingerNoteSchema(AttrsSchema):
    model = AttingerNote

    id = fields.String(required=True)
    number = fields.Integer(required=True)
    field = fields.String(required=True, validate=validate.OneOf(NOTE_FIELDS))
    text = fields.Nested(MarkedTextSchema, required=True)
