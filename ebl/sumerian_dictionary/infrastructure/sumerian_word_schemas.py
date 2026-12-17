from marshmallow import fields, validate

from ebl.sumerian_dictionary.domain.sumerian_word import SumerianWord
from ebl.sumerian_dictionary.infrastructure.sumerian_schema_base import (
    LANGUAGES,
    AttrsSchema,
)
from ebl.sumerian_dictionary.infrastructure.sumerian_word_link_schemas import (
    AliasSchema,
    CompoundLinkSchema,
    CrossReferenceSchema,
    HeadIdField,
    WordLinkSchema,
)
from ebl.sumerian_dictionary.infrastructure.sumerian_word_mark_schemas import (
    AttingerNoteSchema,
    nested_list,
)
from ebl.sumerian_dictionary.infrastructure.sumerian_word_meaning_schemas import (
    DivisionSchema,
    WorkSchema,
)
from ebl.sumerian_dictionary.infrastructure.sumerian_word_part_schemas import (
    AkkadianEquivalentSchema,
    AttestationSchema,
    AttingerFormSchema,
    AttingerSenseSchema,
    CitationSchema,
    EmesalFormSchema,
    Epsd2FormSchema,
    Epsd2SenseSchema,
)
from ebl.sumerian_dictionary.infrastructure.sumerian_word_rendering_schemas import (
    AttingerVariantRenderingSchema,
    Epsd2BaseRenderingSchema,
    RenderingSchema,
    SignedRenderingSchema,
)
from ebl.sumerian_dictionary.infrastructure.sumerian_word_source_schemas import (
    MatchSchema,
    SourcesSchema,
)


def _strings(data_key: str = "") -> fields.List:
    return fields.List(fields.String(), required=True, data_key=data_key or None)


def _nested(schema: type, data_key: str = "") -> fields.List:
    return fields.List(fields.Nested(schema), required=True, data_key=data_key or None)


class SumerianWordBaseSchema(AttrsSchema):
    model = SumerianWord
    top_level = True

    id = fields.String(required=True, data_key="_id")
    citation_form = fields.String(required=True, data_key="citationForm")
    lemma = _strings()
    homonym = fields.String(required=True)
    guide_word = fields.String(required=True, data_key="guideWord")
    pos = fields.String(required=True)
    attinger_pos = fields.String(required=True, data_key="attingerPos")
    language = fields.String(required=True, validate=validate.OneOf(LANGUAGES))
    uncertain = fields.Boolean(required=True)
    stems = _strings()
    determinatives = _strings()
    case_frame = _strings("caseFrame")
    emesal = _nested(EmesalFormSchema)
    attinger_senses = _nested(AttingerSenseSchema, "attingerSenses")
    epsd2_senses = _nested(Epsd2SenseSchema, "epsd2Senses")
    attinger_forms = _nested(AttingerFormSchema, "attingerForms")
    epsd2_forms = _nested(Epsd2FormSchema, "epsd2Forms")
    attinger_key_renderings = _nested(SignedRenderingSchema, "attingerKeyRenderings")
    attinger_variant_renderings = _nested(
        AttingerVariantRenderingSchema, "attingerVariantRenderings"
    )
    epsd2_base_renderings = _nested(Epsd2BaseRenderingSchema, "epsd2BaseRenderings")
    epsd2_form_renderings = _nested(RenderingSchema, "epsd2FormRenderings")
    compounds = _nested(CompoundLinkSchema)
    name_compounds = _nested(CompoundLinkSchema, "nameCompounds")
    cross_references = _nested(CrossReferenceSchema, "crossReferences")
    aliases = _nested(AliasSchema)
    akkadian_equivalents = _nested(AkkadianEquivalentSchema, "akkadianEquivalents")
    citations = _nested(CitationSchema)
    attinger_notes = _nested(AttingerNoteSchema, "attingerNotes")
    attestation = fields.Nested(AttestationSchema, required=True)
    sources = fields.Nested(SourcesSchema, required=True)
    match = fields.Nested(MatchSchema, required=True)
    atf = fields.String(load_default="")
    truncated = fields.Boolean(load_default=False)
    attinger_verb_class = fields.String(data_key="attingerVerbClass", load_default="")
    attinger_meanings = nested_list(DivisionSchema, "attingerMeanings")
    attinger_works = nested_list(WorkSchema, "attingerWorks")


class SumerianWordSchema(SumerianWordBaseSchema):
    head = fields.Nested(WordLinkSchema, allow_none=True, load_default=None)


class SumerianWordDocumentSchema(SumerianWordBaseSchema):
    head = HeadIdField(allow_none=True, load_default=None)
