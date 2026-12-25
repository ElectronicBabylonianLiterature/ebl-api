from marshmallow import Schema, fields, post_dump, post_load, validate

from ebl.lemmatization.domain.lemmatization import LemmaProvenance, ProvenanceSource
from ebl.schemas import NameEnumField


class LemmaProvenanceSchema(Schema):
    source = NameEnumField(ProvenanceSource, required=True)
    run = fields.String(allow_none=True, load_default=None)
    confidence = fields.Float(
        allow_none=True, load_default=None, validate=validate.Range(0, 1)
    )

    @post_dump
    def omit_none(self, data, **kwargs):
        return {key: value for key, value in data.items() if value is not None}

    @post_load
    def make_provenance(self, data, **kwargs):
        return LemmaProvenance(**data)
