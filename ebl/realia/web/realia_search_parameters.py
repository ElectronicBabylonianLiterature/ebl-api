from typing import Mapping

from falcon import Request

DEFAULT_LIMIT = 50
MAXIMUM_LIMIT = 100
PAGING_PARAMETERS = frozenset({"limit", "offset"})


def is_paged(req: Request) -> bool:
    return not PAGING_PARAMETERS.isdisjoint(req.params)


def parse_paging(req: Request) -> Mapping[str, int]:
    limit = req.get_param_as_int("limit", min_value=1) or DEFAULT_LIMIT
    return {
        "limit": min(limit, MAXIMUM_LIMIT),
        "offset": req.get_param_as_int("offset", min_value=0) or 0,
    }
