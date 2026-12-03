from falcon import HTTPBadRequest, Request, Response

from ebl.common.query.parameter_parser import parse_findspot_id
from ebl.errors import DataError
from ebl.fragmentarium.application.findspot_map_data_schema import (
    FindspotMapLocationSchema,
)
from ebl.fragmentarium.application.findspot_map_data_service import (
    MAX_JSON_SAFE_INTEGER,
    FindspotMapDataService,
)


class FindspotMapLocationResource:
    def __init__(self, service: FindspotMapDataService) -> None:
        self._service = service

    def on_get(self, _req: Request, resp: Response, findspot_id: str) -> None:
        try:
            parsed_id = parse_findspot_id({"findspotId": findspot_id})["findspotId"]
        except DataError as error:
            raise HTTPBadRequest(description=str(error)) from error
        if parsed_id > MAX_JSON_SAFE_INTEGER:
            raise HTTPBadRequest(
                description=f"findspotId must not exceed {MAX_JSON_SAFE_INTEGER}"
            )
        location = self._service.find_map_location(parsed_id)
        resp.media = FindspotMapLocationSchema().dump(location)
