from typing import cast

import falcon
from marshmallow import RAISE, Schema, ValidationError, fields

from ebl.errors import DataError
from ebl.fragmentarium.application.annotation_pixels import MAX_BOXES


class AnnotationRowSchema(Schema):
    class Meta:
        unknown = RAISE

    geometry = fields.Raw(required=True)
    data = fields.Raw(required=True)
    cropped_sign = fields.Raw(data_key="croppedSign", allow_none=True)
    pca_clustering = fields.Raw(data_key="pcaClustering", allow_none=True)
    provenance = fields.Raw(allow_none=True)


class AnnotationRequestSchema(Schema):
    class Meta:
        unknown = RAISE

    fragment_number = fields.String(data_key="fragmentNumber", required=True)
    media_id = fields.String(data_key="mediaId", required=True)
    revision = fields.String(required=True)
    annotation_revision = fields.Raw(
        data_key="annotationRevision", required=True, allow_none=True
    )
    text_revision = fields.Raw(data_key="textRevision", required=True, allow_none=True)
    annotations = fields.List(fields.Nested(AnnotationRowSchema), required=True)
    provenance = fields.Raw(allow_none=True)


def load_annotation_request(body: object) -> dict:
    payload = body if isinstance(body, dict) else {}
    entries = payload.get("annotations")
    if isinstance(entries, list) and len(entries) > MAX_BOXES:
        raise DataError(f"Supply a list of at most {MAX_BOXES} annotations.")
    try:
        return cast(dict, AnnotationRequestSchema().load(payload))
    except ValidationError as error:
        if all(key not in payload for key in error.messages):
            raise falcon.HTTPBadRequest(
                description="Specify the photo, all revisions and annotations."
            ) from error
        raise DataError(f"Invalid annotation request: {error.messages}") from error
