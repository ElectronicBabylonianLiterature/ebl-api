from marshmallow import Schema, fields, post_dump, post_load

from ebl.lemmatization.application.provenance_schema import LemmaProvenanceSchema
from ebl.lemmatization.domain.lemmatization import LemmatizationToken


class LemmatizationTokenSchema(Schema):
    value = fields.String(required=True)
    unique_lemma = fields.List(fields.String, load_default=None, data_key="uniqueLemma")
    lemma_provenance = fields.Nested(
        LemmaProvenanceSchema,
        allow_none=True,
        load_default=None,
        data_key="lemmaProvenance",
    )

    @post_dump
    def omit_missing_provenance(self, data, **kwargs):
        if data.get("lemmaProvenance") is None:
            data.pop("lemmaProvenance", None)
        return data

    @post_load
    def make_token(self, data, **kwargs):
        unique_lemma = (
            tuple(data["unique_lemma"]) if data["unique_lemma"] is not None else None
        )
        return LemmatizationToken(data["value"], unique_lemma, data["lemma_provenance"])
