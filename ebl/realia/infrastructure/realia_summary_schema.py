from marshmallow import Schema, fields


class RealiaEntrySummarySchema(Schema):
    id = fields.String(required=True, data_key="_id")
    realia_id = fields.String(required=True, data_key="realiaId")
    related_terms = fields.List(fields.String(), required=True, data_key="relatedTerms")
    type = fields.List(fields.String(), required=True)
    wikidata_id = fields.List(fields.String(), required=True, data_key="wikidataId")
    reference_type = fields.List(
        fields.String(), required=True, data_key="referenceType"
    )
    reallexikon_count = fields.Integer(required=True, data_key="reallexikonCount")
    afo_register_count = fields.Integer(required=True, data_key="afoRegisterCount")
    ebl_realia_count = fields.Integer(required=True, data_key="eblRealiaCount")
    reference_count = fields.Integer(required=True, data_key="referenceCount")


class RealiaSearchPageSchema(Schema):
    total = fields.Integer(required=True)
    entries = fields.List(fields.Nested(RealiaEntrySummarySchema), required=True)
