import bson
from bson.errors import InvalidDocument

from ebl.errors import DataError

BSON_ENCODING_ERRORS = (InvalidDocument, OverflowError, UnicodeEncodeError)


def create_mongo_entry(entry: dict) -> dict:
    return {("_id" if key == "id" else key): value for key, value in entry.items()}


def create_object_entry(entry: dict) -> dict:
    return {("id" if key == "_id" else key): value for key, value in entry.items()}


def ensure_storable(entry: dict) -> None:
    try:
        bson.encode(create_mongo_entry(entry))
    except BSON_ENCODING_ERRORS as error:
        raise DataError(f"Bibliography entry cannot be stored: {error}") from error
