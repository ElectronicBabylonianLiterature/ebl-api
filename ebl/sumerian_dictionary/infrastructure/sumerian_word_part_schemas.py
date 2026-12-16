from marshmallow import fields, validate

from ebl.sumerian_dictionary.domain.sumerian_word import (
    AkkadianEquivalent,
    Attestation,
    AttestationPeriod,
    AttingerForm,
    AttingerSense,
    Citation,
    EmesalForm,
    Epsd2Form,
    Epsd2Sense,
    FormTag,
    FormTagCode,
)
from ebl.sumerian_dictionary.infrastructure.sumerian_schema_base import (
    ATTINGER_SOURCE,
    BORGER_SOURCE,
    FORM_PARTS,
    AttrsSchema,
)
from ebl.sumerian_dictionary.infrastructure.sumerian_word_mark_schemas import (
    nested_list,
    part_note_call_schema,
)


class AttingerSenseSchema(AttrsSchema):
    model = AttingerSense

    meaning = fields.String(required=True)
    lang = fields.String(required=True)
    entry_id = fields.String(required=True, data_key="entryId")


class Epsd2SenseSchema(AttrsSchema):
    model = Epsd2Sense

    num = fields.String(required=True)
    meaning = fields.String(required=True)
    lang = fields.String(required=True)


class AttingerFormSchema(AttrsSchema):
    model = AttingerForm

    spelling = fields.String(required=True)
    non_standard = fields.Boolean(required=True, data_key="nonStandard")
    attestations = fields.String(load_default="")
    heading = fields.String(load_default="")
    form = fields.String(load_default="")
    note_calls = nested_list(part_note_call_schema(FORM_PARTS), "noteCalls")


class FormTagCodeSchema(AttrsSchema):
    model = FormTagCode

    code = fields.String(required=True)
    meaning = fields.String(load_default="")
    label = fields.String(load_default="")


class FormTagSchema(AttrsSchema):
    model = FormTag

    form = fields.String(required=True)
    count = fields.Integer(required=True)
    codes = fields.List(fields.Nested(FormTagCodeSchema), required=True)


class Epsd2FormSchema(AttrsSchema):
    model = Epsd2Form

    spelling = fields.String(required=True)
    count = fields.Integer(required=True)
    percent = fields.Float(required=True)
    tags = nested_list(FormTagSchema)


class EmesalFormSchema(AttrsSchema):
    model = EmesalForm

    form = fields.String(required=True)
    source = fields.String(required=True, validate=validate.OneOf(ATTINGER_SOURCE))


class CitationSchema(AttrsSchema):
    model = Citation

    work = fields.String(required=True)
    passage = fields.String(load_default="")
    etcsl = fields.String(load_default="")
    composition_id = fields.String(data_key="compositionId", load_default="")


class AkkadianEquivalentSchema(AttrsSchema):
    model = AkkadianEquivalent

    word_id = fields.String(required=True, data_key="wordId")
    source = fields.String(required=True, validate=validate.OneOf(BORGER_SOURCE))
    index_numbers = fields.String(data_key="indexNumbers", load_default="")


class AttestationPeriodSchema(AttrsSchema):
    model = AttestationPeriod

    name = fields.String(required=True)
    epsd2 = fields.List(fields.String(), required=True)
    ebl = fields.Boolean(required=True)


class AttestationSchema(AttrsSchema):
    model = Attestation

    count = fields.Integer(load_default=0)
    periods = nested_list(AttestationPeriodSchema)
