import falcon

from ebl.errors import DataError
from ebl.fragmentarium.application.annotations_service import AnnotationsService
from ebl.fragmentarium.application.annotation_target import (
    AnnotationForbidden,
    AnnotationTarget,
)
from ebl.fragmentarium.web.annotation_request_schema import load_annotation_request
from ebl.fragmentarium.web.dtos import parse_museum_number
from ebl.users.web.require_scope import require_scope
from ebl.users.web.user_request import UserRequest


def private(response: falcon.Response) -> None:
    response.set_header("Cache-Control", "private, no-store")
    response.set_header("Vary", "Authorization")


class AnnotationResource:
    def __init__(self, service: AnnotationsService | None) -> None:
        self._service = service

    def _enabled(self, resp: falcon.Response) -> AnnotationsService:
        private(resp)
        if self._service is None:
            raise falcon.HTTPServiceUnavailable(
                description="Enable the media API to annotate photos."
            )
        return self._service

    @falcon.before(require_scope, "annotate:fragments")
    def on_post(self, req: UserRequest, resp: falcon.Response, number: str) -> None:
        service = self._enabled(resp)
        body = load_annotation_request(req.media)
        if body["fragment_number"] != number:
            raise DataError("Fragment numbers do not match.")
        target = AnnotationTarget.parse(
            parse_museum_number(number), body["media_id"], body["revision"]
        )
        try:
            resp.media = service.update(
                target,
                req.context.user,
                body["annotation_revision"],
                body["annotations"],
                body["text_revision"],
            )
        except AnnotationForbidden as error:
            raise falcon.HTTPForbidden() from error

    @falcon.before(require_scope, "annotate:fragments")
    def on_get(self, req: UserRequest, resp: falcon.Response, number: str) -> None:
        service = self._enabled(resp)
        if not all(
            isinstance(req.params.get(field), str) for field in ("mediaId", "revision")
        ):
            raise falcon.HTTPBadRequest(
                description="Select one photo ID and original revision."
            )
        target = AnnotationTarget.parse(
            parse_museum_number(number), req.params["mediaId"], req.params["revision"]
        )
        generate = req.params.get("generateAnnotations", "false")
        if generate not in ("true", "false"):
            raise DataError("generateAnnotations must be true or false.")
        try:
            resp.media = service.find(target, req.context.user, generate == "true")
        except AnnotationForbidden as error:
            raise falcon.HTTPForbidden() from error
