import time
from typing import Sequence

import attr
from falcon import HTTP_OK, HTTPMethodNotAllowed, Request, Response
from falcon_caching import Cache

from ebl.cache.application.cache import DEFAULT_TIMEOUT, cache_control
from ebl.realia.application.realia_repository import RealiaRepository
from ebl.realia.infrastructure.realia_schemas import RealiaEntrySchema
from ebl.realia.infrastructure.realia_summary_schema import RealiaSearchPageSchema
from ebl.realia.web.realia_search_parameters import is_paged, parse_paging


class RealiaResource:
    def __init__(self, realia_repository: RealiaRepository) -> None:
        self._realia_repository = realia_repository

    def on_get(self, _req: Request, resp: Response, entry_id: str) -> None:
        entry = self._realia_repository.find(entry_id)
        resp.media = RealiaEntrySchema().dump(entry)


class RealiaLemmaSink:
    _allowed_methods = ["GET", "OPTIONS"]

    def __init__(self, realia_repository: RealiaRepository) -> None:
        self._resource = RealiaResource(realia_repository)

    def __call__(self, req: Request, resp: Response, entry_id: str) -> None:
        if req.method == "OPTIONS":
            resp.set_header("Allow", ", ".join(self._allowed_methods))
            resp.status = HTTP_OK
            return
        if req.method != "GET":
            raise HTTPMethodNotAllowed(self._allowed_methods)
        self._resource.on_get(req, resp, entry_id)


class RealiaByIdResource:
    def __init__(self, realia_repository: RealiaRepository) -> None:
        self._realia_repository = realia_repository

    def on_get(self, _req: Request, resp: Response, realia_id: str) -> None:
        entry = self._realia_repository.find_by_realia_id(realia_id)
        resp.media = RealiaEntrySchema().dump(entry)


class RealiaSearchResource:
    def __init__(self, realia_repository: RealiaRepository) -> None:
        self._realia_repository = realia_repository

    def on_get(self, req: Request, resp: Response) -> None:
        query = req.get_param("query", default="") or ""
        if is_paged(req):
            page = self._realia_repository.search_page(query, **parse_paging(req))
            resp.media = RealiaSearchPageSchema().dump(page)
        else:
            entries = self._realia_repository.search(query)
            resp.media = RealiaEntrySchema(many=True).dump(entries)


@attr.s(frozen=True, auto_attribs=True)
class RealiaIdListing:
    computed_at: float
    identifiers: Sequence[str]

    @property
    def age_in_seconds(self) -> int:
        return max(0, int(time.time() - self.computed_at))


class RealiaListResource:
    def __init__(self, realia_repository: RealiaRepository, cache: Cache) -> None:
        @cache.memoize(DEFAULT_TIMEOUT)
        def list_non_redirect_ids() -> RealiaIdListing:
            return RealiaIdListing(
                time.time(), realia_repository.list_non_redirect_ids()
            )

        self._list_non_redirect_ids = list_non_redirect_ids

    @cache_control(["public", f"max-age={DEFAULT_TIMEOUT}"])
    def on_get(self, _req: Request, resp: Response) -> None:
        listing = self._list_non_redirect_ids()
        resp.set_header("Age", str(listing.age_in_seconds))
        resp.media = listing.identifiers
