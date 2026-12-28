from marshmallow import fields, Schema, pre_dump, post_load
from marshmallow.validate import Length, OneOf, Range, Regexp

from ebl.bibliography.domain.reference import ReferenceType
from ebl.schemas import ValueEnumField
from ebl.dictionary.domain.word import WordOrigin
from ebl.dictionary.domain.word_query import AttestedPeriod, WordSource


SED_URL = r"^https?://sed-online\.ru/{}/\d+$"
SED_LEVELS = ("PS", "PWS", "PCS", "PNWS", "PArm", "PC", "Areal")
PLACES = (
    "Mari",
    "Nuzi",
    "Alalakh",
    "Ugarit",
    "Amarna",
    "Hattusa",
    "Emar",
    "Ekalte",
    "Susa",
    "Qatna",
)
PERIODS = [
    period.value for period in AttestedPeriod if period != AttestedPeriod.NOT_STATED
]


def attestation_sources():
    return fields.List(
        fields.String(validate=OneOf([source.value for source in WordSource])),
        required=True,
        validate=Length(1),
    )


def lemma():
    return fields.List(fields.String(), required=True, validate=Length(1))


def attested():
    return fields.Boolean(required=True)


def homonym():
    return fields.String(required=True)


def meaning():
    return fields.String(required=True)


def notes():
    return fields.List(fields.String(), required=True)


class VowelSchema(Schema):
    value = fields.List(fields.String(), required=True)
    notes = notes()


class FormSchema(Schema):
    lemma = lemma()
    notes = notes()
    attested = attested()
    origin = fields.List(
        fields.String(validate=OneOf([origin.value for origin in WordOrigin]))
    )
    isGhostWord = fields.Boolean()


class LogogramSchema(Schema):
    logogram = fields.List(fields.String(), required=True, validate=Length(1))
    notes = notes()


class DerivedSchema(Schema):
    lemma = lemma()
    notes = notes()
    homonym = homonym()
    isNew = fields.Boolean()


class DerivedFromSchema(Schema):
    lemma = fields.List(fields.String(), required=True)
    notes = notes()
    homonym = homonym()


class EntrySchema(Schema):
    meaning = meaning()
    vowels = fields.Nested(VowelSchema, many=True, required=True)


class AmplifiedMeaningSchema(Schema):
    key = fields.String(required=True)
    meaning = meaning()
    vowels = fields.Nested(VowelSchema, many=True, required=True)
    entries = fields.Nested(EntrySchema, many=True, required=True)


class OraccWordSchema(Schema):
    lemma = fields.String(required=True)
    guideWord = fields.String(required=True)


class WordReferenceSchema(Schema):
    id = fields.String(required=True, validate=Length(1))
    type = fields.String(
        required=True,
        validate=OneOf([reference_type.name for reference_type in ReferenceType]),
    )
    pages = fields.String(required=True)
    notes = fields.String(required=True)
    linesCited = fields.List(fields.String(), required=True)
    document = fields.Dict(allow_none=True)
    group = fields.String(validate=Length(1))


class DalConcordanceSchema(Schema):
    AHw = fields.String(allow_none=True)
    CDA = fields.String(allow_none=True)
    CAD = fields.String(allow_none=True)
    SAD = fields.String(allow_none=True)
    eSAD = fields.String(allow_none=True)


class DalRecordSchema(Schema):
    id = fields.String(required=True, validate=Length(1))
    lemma = fields.String(required=True)
    translation = fields.String(load_default="")
    pos = fields.String(allow_none=True)
    references = fields.Nested(DalConcordanceSchema, load_default=None, allow_none=True)
    bibliography = fields.String(allow_none=True)
    discussion = fields.String(allow_none=True)
    lastEdited = fields.Raw(allow_none=True)
    version = fields.Raw(allow_none=True)


class NominalPatternSchema(Schema):
    pattern = fields.String(required=True, validate=Length(1))
    ending = fields.String()
    checked = fields.Boolean()
    uncertain = fields.Boolean()


class WordCreationSchema(Schema):
    source = fields.String(
        required=True, validate=OneOf([origin.value for origin in WordOrigin])
    )
    note = fields.String()


class LadEntrySchema(Schema):
    id = fields.String(required=True, validate=Length(1))
    lemma = fields.String(required=True, validate=Length(1))
    meaning = fields.String(load_default="")


class ArchibabLinkSchema(Schema):
    lemma = fields.String(required=True, validate=Length(1))
    meaning = fields.String(load_default="")


class OraccLinkSchema(Schema):
    id = fields.String(required=True, validate=Length(1))
    citationForm = fields.String(required=True)
    guideWord = fields.String(required=True)


class CorpusLinksSchema(Schema):
    dapca = fields.Boolean(load_default=False)
    archibab = fields.Nested(ArchibabLinkSchema, many=True, load_default=list)
    oracc = fields.Nested(OraccLinkSchema, many=True, load_default=list)


class AkkadischeGlossareUndIndicesSchema(Schema):
    mainWord = fields.String(required=True)
    note = fields.String(required=True)
    reference = fields.String(required=True)
    AfO = fields.String(required=True)
    agiID = fields.String(required=True)
    isInIndex = fields.Boolean()


class SedEntrySchema(Schema):
    url = fields.String(required=True, validate=Regexp(SED_URL.format("words")))
    level = fields.String(validate=OneOf(SED_LEVELS))
    form = fields.String(validate=Length(1))
    reconstructionUrl = fields.String(
        validate=Regexp(SED_URL.format("reconstructions"))
    )


class AttestedPeriodSchema(Schema):
    name = fields.String(required=True, validate=OneOf(PERIODS))
    sources = attestation_sources()


class AttestedPlaceSchema(Schema):
    name = fields.String(required=True, validate=OneOf(PLACES))
    sources = attestation_sources()


class AttestedInSchema(Schema):
    periods = fields.Nested(AttestedPeriodSchema, many=True, load_default=list)
    places = fields.Nested(AttestedPlaceSchema, many=True, load_default=list)


class WordSchema(Schema):
    _id = fields.String(required=True)
    lemma = lemma()
    homonym = homonym()
    attested = attested()
    legacyLemma = fields.String(required=True)
    spellingRevision = fields.Integer(strict=True, validate=Range(min=1))
    forms = fields.Nested(FormSchema, required=True, many=True)
    meaning = meaning()
    logograms = fields.Nested(LogogramSchema, required=True, many=True)
    derived = fields.List(
        fields.List(fields.Nested(DerivedSchema), validate=Length(1)), required=True
    )
    derivedFrom = fields.Nested(DerivedFromSchema, required=True, allow_none=True)
    amplifiedMeanings = fields.Nested(AmplifiedMeaningSchema, required=True, many=True)
    source = fields.String()
    roots = fields.List(fields.String())
    pos = fields.List(fields.String(), required=True)
    namedEntityTags = fields.List(fields.String(), load_default=list, dump_default=list)
    guideWord = fields.String(validate=Length(1), required=True)
    arabicGuideWord = fields.String(required=True)
    oraccWords = fields.Nested(OraccWordSchema, required=True, many=True)
    akkadischeGlossareUndIndices = fields.Nested(
        AkkadischeGlossareUndIndicesSchema, load_default=None, many=True
    )
    cdaAddenda = fields.String()
    supplementsAkkadianDictionaries = fields.String()
    origin = fields.List(ValueEnumField(WordOrigin), required=True)
    references = fields.Nested(WordReferenceSchema, many=True)
    lad = fields.Nested(LadEntrySchema, many=True)
    dal = fields.Nested(DalRecordSchema, many=True)
    sadLabel = fields.String()
    isGhostWord = fields.Boolean()
    nominalPattern = fields.Nested(NominalPatternSchema)
    corpusLinks = fields.Nested(CorpusLinksSchema)
    createdFrom = fields.Nested(WordCreationSchema)
    sed = fields.Nested(SedEntrySchema, many=True)
    attestedIn = fields.Nested(AttestedInSchema)

    @pre_dump
    def _coerce_origin_for_dump(self, data, **kwargs):
        obj = dict(data) if isinstance(data, dict) else data
        origin = obj.get("origin") if isinstance(obj, dict) else None
        if isinstance(origin, str):
            obj["origin"] = [WordOrigin(origin)]
        elif isinstance(origin, list) and origin and isinstance(origin[0], str):
            obj["origin"] = [WordOrigin(item) for item in origin]
        return obj

    @post_load
    def _normalize_origin_after_load(self, data, **kwargs):
        origin = data.get("origin")
        if isinstance(origin, list):
            data["origin"] = [
                item.value if isinstance(item, WordOrigin) else item for item in origin
            ]
        elif isinstance(origin, WordOrigin):
            data["origin"] = [origin.value]
        return data


class ProperNounCreationRequestSchema(Schema):
    lemma = fields.String(required=True, validate=Length(min=1))
    namedEntityTags = fields.List(fields.String(), load_default=[])
