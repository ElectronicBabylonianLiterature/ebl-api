import falcon
from falcon import Request, Response

from ebl.common.domain.period import Period
from ebl.fragmentarium.web.annotations import private
from ebl.fragmentarium.application.annotations_repository import SignFilters
from ebl.fragmentarium.application.cropped_annotations_service import (
    CroppedAnnotationService,
)

ABBREV_TO_NAME = {period.value[1]: period.value[0] for period in Period}


class CroppedAnnotationsResource:
    def __init__(self, cropped_annotations_service: CroppedAnnotationService):
        self._cropped_annotations_service = cropped_annotations_service

    def on_get(self, req: Request, resp: Response, sign_name: str) -> None:
        centroids_only = req.get_param_as_bool("centroids_only", default=False)
        include_unclustered = req.get_param_as_bool(
            "include_unclustered", default=False
        )

        private(resp)
        cropped_signs = self._cropped_annotations_service.find_annotations_by_sign(
            sign_name,
            user=req.context["user"],
            cursor=req.get_param("cursor"),
            offset=req.get_param_as_int("offset", min_value=0, max_value=2147483647),
            filters=SignFilters(
                centroids_only=bool(centroids_only),
                include_unclustered=bool(include_unclustered),
            ),
        )
        resp.media = cropped_signs


class ClusterCroppedAnnotationsResource:
    def __init__(self, cropped_annotations_service: CroppedAnnotationService):
        self._cropped_annotations_service = cropped_annotations_service

    def on_get(
        self, req: Request, resp: Response, sign_name: str, cluster_id: str
    ) -> None:
        script_filter = req.get_param("script")

        if not script_filter:
            resp.status = falcon.HTTP_BAD_REQUEST
            resp.media = {
                "error": "Query parameter 'script' is required for cluster queries"
            }
            return

        script_filter = ABBREV_TO_NAME.get(script_filter, script_filter)

        private(resp)
        cropped_signs = self._cropped_annotations_service.find_annotations_by_sign(
            sign_name,
            user=req.context["user"],
            cursor=req.get_param("cursor"),
            offset=req.get_param_as_int("offset", min_value=0, max_value=2147483647),
            filters=SignFilters(cluster_id=cluster_id, script_filter=script_filter),
        )
        resp.media = cropped_signs
