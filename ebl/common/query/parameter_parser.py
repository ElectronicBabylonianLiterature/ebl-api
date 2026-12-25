from typing import Sequence, Dict, Callable
from ebl.common.query.query_result import LemmaQueryType
from ebl.errors import DataError
from ebl.lemmatization.domain.lemmatization import ProvenanceSource
from ebl.transliteration.application.transliteration_query_factory import (
    TransliterationQueryFactory,
)

COUNT_MODES = ("exact", "none", "page")
MAX_QUERY_LIMIT = 200
MAX_SIGNED_INT64 = 2**63 - 1
MAX_FINDSPOT_ID = MAX_SIGNED_INT64
MAX_FINDSPOT_ID_RAW_LENGTH = 64
MAX_FINDSPOT_IDS = 200
MAX_FINDSPOT_IDS_RAW_LENGTH = 4096


def parse_integer_field(field: str) -> Callable[[Dict], Dict]:
    def parse_integer(parameters: Dict) -> Dict:
        if field not in parameters:
            return parameters

        value = parameters[field]

        try:
            return {**parameters, field: int(value)}
        except (TypeError, ValueError) as error:
            raise DataError(
                f"{field} must be integer, got {value!r} instead"
            ) from error

    return parse_integer


def parse_non_negative_integer_field(field: str) -> Callable[[Dict], Dict]:
    parse_integer = parse_integer_field(field)

    def parse_non_negative_integer(parameters: Dict) -> Dict:
        parameters = parse_integer(parameters)
        value = parameters.get(field, 0)
        if value < 0:
            raise DataError(f"{field} must be non-negative")
        if value > MAX_SIGNED_INT64:
            raise DataError(f"{field} exceeds the maximum supported integer")
        return parameters

    return parse_non_negative_integer


def parse_limit(parameters: Dict) -> Dict:
    parameters = parse_integer_field("limit")(parameters)
    if "limit" not in parameters:
        return parameters
    if parameters["limit"] < 1:
        raise DataError(f"limit must be at least 1, got {parameters['limit']} instead")
    return {**parameters, "limit": min(parameters["limit"], MAX_QUERY_LIMIT)}


def parse_lines(lines: Sequence[str]) -> Sequence[int]:
    try:
        return [int(line) for line in lines]
    except ValueError as error:
        raise DataError(
            f"lines must be a list of integers, got {lines} instead"
        ) from error


def parse_transliteration(
    transliteration_query_factory: TransliterationQueryFactory,
) -> Callable[[Dict], Dict]:
    def _parse(parameters: Dict) -> Dict:
        if "transliteration" not in parameters:
            return parameters

        return {
            **parameters,
            "transliteration": [
                transliteration_query_factory.create(line).regexp
                for line in parameters["transliteration"].strip().split("\n")
                if line
            ],
        }

    return _parse


def parse_lemmas(parameters: Dict) -> Dict:
    if "lemmas" not in parameters:
        return parameters

    lemmas = parameters["lemmas"].split("+")

    try:
        lemma_operator = LemmaQueryType[
            (
                "AND"
                if len(lemmas) == 1
                else parameters.get("lemmaOperator", "and").upper()
            )
        ]
    except KeyError as error:
        raise DataError(
            f"unexpected lemmaOperator {parameters['lemmaOperator']!r}"
        ) from error

    return {
        **parameters,
        "lemmas": lemmas,
        "lemmaOperator": lemma_operator,
    }


def parse_lemma_source(parameters: Dict) -> Dict:
    if "lemmaSource" not in parameters:
        return parameters

    source = parameters["lemmaSource"]
    if source not in ProvenanceSource.__members__:
        raise DataError(f"unexpected lemmaSource {source!r}")

    return parameters


def parse_pages(parameters: Dict) -> Dict:
    if "pages" not in parameters:
        return parameters

    if "bibId" not in parameters:
        raise DataError("Name, Year or Title required")
    pages = parameters["pages"]

    return {**parameters, "pages": pages}


def parse_genre(parameters: Dict) -> Dict:
    value = parameters.get("genre", "")
    if not isinstance(value, str):
        raise DataError("genre must be a single colon-separated string")
    genre = value.split(":")

    return {**parameters, "genre": genre} if any(genre) else parameters


def _parse_findspot_id(value: object, field: str) -> int:
    if not isinstance(value, str):
        raise DataError(f"{field} must be a single string")
    if len(value) > MAX_FINDSPOT_ID_RAW_LENGTH:
        raise DataError(
            f"{field} must not exceed {MAX_FINDSPOT_ID_RAW_LENGTH} characters"
        )
    normalized = value.strip()
    if not normalized or not normalized.isascii() or not normalized.isdecimal():
        raise DataError(f"{field} must be a non-negative decimal integer")

    parsed = int(normalized)
    if parsed > MAX_FINDSPOT_ID:
        raise DataError(f"{field} must not exceed {MAX_FINDSPOT_ID}")
    return parsed


def parse_findspot_id(parameters: Dict) -> Dict:
    if "findspotId" not in parameters:
        return parameters

    return {
        **parameters,
        "findspotId": _parse_findspot_id(parameters["findspotId"], "findspotId"),
    }


def parse_findspot_ids(parameters: Dict) -> Dict:
    if "findspotIds" not in parameters:
        return parameters

    raw = parameters["findspotIds"]
    if not isinstance(raw, str):
        raise DataError("findspotIds must be a single comma-separated string")
    if len(raw) > MAX_FINDSPOT_IDS_RAW_LENGTH:
        raise DataError(
            f"findspotIds must not exceed {MAX_FINDSPOT_IDS_RAW_LENGTH} characters"
        )
    values = [item.strip() for item in raw.split(",")]
    if len(values) > MAX_FINDSPOT_IDS:
        raise DataError(
            f"findspotIds must not contain more than {MAX_FINDSPOT_IDS} values"
        )
    if not values or any(not value for value in values):
        raise DataError("findspotIds must not contain empty values")

    ids = [_parse_findspot_id(value, "findspotIds") for value in values]
    selected_ids = set(ids)
    if (findspot_id := parameters.get("findspotId")) is not None:
        if isinstance(findspot_id, str):
            findspot_id = _parse_findspot_id(findspot_id, "findspotId")
        selected_ids.add(findspot_id)
    if len(selected_ids) > MAX_FINDSPOT_IDS:
        raise DataError(
            f"findspotId and findspotIds must not select more than "
            f"{MAX_FINDSPOT_IDS} values"
        )

    return {**parameters, "findspotIds": sorted(set(ids))}


def parse_count(parameters: Dict) -> Dict:
    if "count" not in parameters:
        return parameters

    count = parameters["count"]
    if count not in COUNT_MODES:
        raise DataError(f"unexpected count {count!r}")
    return parameters
