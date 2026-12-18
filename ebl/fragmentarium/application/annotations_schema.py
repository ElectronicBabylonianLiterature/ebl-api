from marshmallow import EXCLUDE, Schema, fields, post_load, post_dump
import pydash
from ebl.fragmentarium.application.cropped_sign_image import CroppedSignSchema
from ebl.fragmentarium.application.fragment_fields_schemas import ScriptSchema
from ebl.fragmentarium.domain.annotation import (
    Geometry,
    AnnotationData,
    Annotation,
    Annotations,
    AnnotationValueType,
    PcaClustering,
)
from ebl.fragmentarium.domain.fragment import Script
from ebl.transliteration.domain.museum_number import MuseumNumber
from ebl.schemas import ValueEnumField


class GeometrySchema(Schema):
    x = fields.Float(required=True)
    y = fields.Float(required=True)
    width = fields.Float(required=True)
    height = fields.Float(required=True)

    @post_load
    def make_geometry(self, data, **kwargs):
        return Geometry(**data)


class AnnotationDataSchema(Schema):
    id = fields.String(required=True)
    type = ValueEnumField(
        AnnotationValueType, load_default=AnnotationValueType.HAS_SIGN
    )
    sign_name = fields.String(load_default="", data_key="signName")
    value = fields.String(required=True)
    path = fields.List(fields.Int(strict=True), required=True)

    @post_load
    def make_data(self, data, **kwargs):
        return AnnotationData(**data)


class PcaClusteringSchema(Schema):
    cluster_id = fields.String(required=True, data_key="clusterId")
    cluster_rank = fields.Integer(required=True, data_key="clusterRank")
    form = fields.String(required=True)
    is_centroid = fields.Boolean(required=True, data_key="isCentroid")
    cluster_size = fields.Integer(required=True, data_key="clusterSize")
    is_main = fields.Boolean(required=True, data_key="isMain")

    @post_load
    def make_pca_clustering(self, data, **kwargs):
        return PcaClustering(**data)

    @post_dump
    def filter_none(self, data, **kwargs):
        return pydash.omit_by(data, pydash.is_none)


class AnnotationSchema(Schema):
    geometry = fields.Nested(GeometrySchema(), required=True)
    data = fields.Nested(AnnotationDataSchema(), required=True)
    cropped_sign = fields.Nested(
        CroppedSignSchema(), load_default=None, data_key="croppedSign"
    )
    pca_clustering = fields.Nested(
        PcaClusteringSchema(), load_default=None, data_key="pcaClustering"
    )

    @post_load
    def make_annotation(self, data, **kwargs):
        return Annotation(**data)

    @post_dump
    def filter_none(self, data, **kwargs):
        return pydash.omit_by(data, pydash.is_none)


class AnnotationsSchema(Schema):
    fragment_number = fields.String(required=True, data_key="fragmentNumber")
    provenance = fields.String(required=False, load_default=None)
    annotations = fields.List(fields.Nested(AnnotationSchema(), required=True))

    @post_load
    def make_annotation(self, data, **kwargs):
        data["fragment_number"] = MuseumNumber.of(data["fragment_number"])
        return Annotations(**data)

    @post_dump
    def filter_none(self, data, **kwargs):
        return pydash.omit_by(data, pydash.is_none)


class AnnotationsWithScriptSchema(AnnotationsSchema):
    annotations = fields.List(
        fields.Nested(AnnotationSchema(), unknown=EXCLUDE, required=True)
    )
    script = fields.Nested(ScriptSchema(), load_default=Script())


def response(document: dict) -> dict:
    return {
        key: document[key]
        for key in (
            "fragmentNumber",
            "mediaId",
            "revision",
            "annotationRevision",
            "annotations",
            "provenance",
            "textRevision",
        )
        if key in document
    }
