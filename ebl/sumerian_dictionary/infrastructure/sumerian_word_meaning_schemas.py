from marshmallow import fields, validate

from ebl.sumerian_dictionary.domain.sumerian_word_meanings import (
    Division,
    Sense,
    SenseGroup,
    TreeAttestation,
    Work,
)
from ebl.sumerian_dictionary.infrastructure.sumerian_schema_base import (
    ATTESTATION_PARTS,
    DIVISIONS,
    EDITIONS,
    SENSE_PARTS,
    AttrsSchema,
)
from ebl.sumerian_dictionary.infrastructure.sumerian_word_mark_schemas import (
    HeadwordMarkSchema,
    MarkedTextSchema,
    NoteCallSchema,
    nested_list,
    part_mark_schema,
    part_note_call_schema,
)


def _text() -> fields.String:
    return fields.String(required=True)


def _optional_text(data_key: str = "") -> fields.String:
    return fields.String(data_key=data_key or None, load_default="")


class SenseSchema(AttrsSchema):
    model = Sense

    number = fields.Integer(required=True)
    qualifier = _text()
    gloss = _text()
    quoted = fields.Boolean(required=True)
    context = _text()
    separator = _text()
    english = _text()
    note_calls = nested_list(part_note_call_schema(SENSE_PARTS), "noteCalls")
    marks = nested_list(part_mark_schema(SENSE_PARTS))


class TreeAttestationSchema(AttrsSchema):
    model = TreeAttestation

    context = _text()
    work = _text()
    passage = _text()
    comment = _text()
    separator = _text()
    edition = fields.String(required=True, validate=validate.OneOf(EDITIONS))
    etcsl = _optional_text()
    composition_id = _optional_text("compositionId")
    abbreviation_id = _optional_text("abbreviationId")
    note_calls = nested_list(part_note_call_schema(ATTESTATION_PARTS), "noteCalls")
    marks = nested_list(part_mark_schema(ATTESTATION_PARTS))


class SenseGroupSchema(AttrsSchema):
    model = SenseGroup

    senses = fields.List(fields.Nested(SenseSchema), required=True)
    attestations = nested_list(TreeAttestationSchema)


class DivisionSchema(AttrsSchema):
    model = Division

    division = fields.String(required=True, validate=validate.OneOf(DIVISIONS))
    label = _text()
    groups = fields.List(fields.Nested(SenseGroupSchema), required=True)
    note_calls = nested_list(NoteCallSchema, "noteCalls")
    marks = nested_list(HeadwordMarkSchema)


class WorkSchema(AttrsSchema):
    model = Work

    work = _text()
    title = _text()
    references = fields.Nested(MarkedTextSchema, required=True)
    composition_id = _optional_text("compositionId")
    abbreviation_id = _optional_text("abbreviationId")
    etcsl = _optional_text()
