"""Keyset pagination over individual sign images or whole overview clusters."""

from base64 import b64decode, urlsafe_b64encode
from collections.abc import Iterator
import json

from ebl.errors import DataError
from ebl.mongo_collection import MongoCollection

SIGN_ORDER = {"annotations.data.signName": 1, "fragmentNumber": 1, "mediaId": 1}
CLUSTER_WINDOW = 256


def encode_cursor(key: dict) -> str:
    return urlsafe_b64encode(
        json.dumps(
            list(key.values()), separators=(",", ":"), ensure_ascii=False
        ).encode()
    ).decode()


def decode_cursor(token: str | None) -> dict | None:
    if token is None or token == "start":
        return None
    try:
        if len(token) <= 4096:
            parts = json.loads(b64decode(token, altchars=b"-_", validate=True))
            if (
                isinstance(parts, list)
                and len(parts) == 3
                and all(isinstance(value, str) for value in parts)
            ):
                # BSON strings cannot contain unpaired surrogates.
                for part in parts:
                    part.encode("utf-8")
                return {"source": parts[0], "id": parts[1], "entry": parts[2]}
    except (ValueError, RecursionError):
        pass
    raise DataError("Invalid sign image cursor.")


def _cluster_rows(
    collection: MongoCollection, pipeline: list[dict], after: dict | None
) -> Iterator[dict]:
    """Bound the sort but keep scanning until a readable member is found."""
    match = pipeline[0]["$match"]
    entry = {
        **match["annotations"]["$elemMatch"],
        "pcaClustering.clusterId": {"$exists": True},
    }
    stages = [
        {"$match": {**match, "annotations": {"$elemMatch": entry}}},
        *pipeline[1:],
        {"$unwind": "$annotations"},
        {"$match": {"annotations.pcaClustering.clusterId": {"$exists": True}}},
        {
            "$set": {
                "pageKey": {
                    "source": "",
                    "id": {"$ifNull": ["$script.period", "None"]},
                    "entry": "$annotations.pcaClustering.clusterId",
                }
            }
        },
        {
            "$set": {
                "candidate": {
                    "page": "$pageKey",
                    "rank": {"$cond": ["$annotations.pcaClustering.isCentroid", 0, 1]},
                    "fragment": "$fragmentNumber",
                    "media": "$mediaId",
                    "box": "$annotations.data.id",
                }
            }
        },
    ]
    if after:
        stages.append({"$match": {"pageKey": {"$gt": after}}})
    resume: list[dict] = []
    while True:
        query = [
            *stages,
            *resume,
            {"$sort": {"candidate": 1}},
            {"$limit": CLUSTER_WINDOW},
        ]
        last = None
        count = 0
        with collection.aggregate(query) as rows:
            for row in rows:
                count += 1
                last = row["candidate"]
                yield {**row, "annotations": [row["annotations"]]}
        if count < CLUSTER_WINDOW or last is None:
            return
        resume = [{"$match": {"candidate": {"$gt": last}}}]


def page_rows(
    collection: MongoCollection, pipeline: list[dict], cursor: str, overview: bool
) -> Iterator[dict]:
    """Stream ordered photos and sort at most one photo's boxes in memory."""
    after = decode_cursor(cursor)
    if overview and (not after or not after["source"]):
        yield from _cluster_rows(collection, pipeline, after)
    match = dict(pipeline[0]["$match"])
    entry = match["annotations"]["$elemMatch"]
    match["annotations.data.signName"] = entry["data.signName"]
    if overview:
        match["annotations"] = {"$elemMatch": {**entry, "pcaClustering": None}}
    if after and after["source"]:
        match["fragmentNumber"] = {"$gte": after["source"]}
    query = [
        {"$match": match},
        {"$sort": {"fragmentNumber": 1, "mediaId": 1}},
        *pipeline[1:],
    ]
    with collection.aggregate(query, batchSize=32) as rows:
        for row in rows:
            boxes = sorted(row["annotations"], key=lambda box: box["data"]["id"])
            for box in boxes:
                if overview and box.get("pcaClustering"):
                    continue
                key = {
                    "source": row["fragmentNumber"],
                    "id": row["mediaId"],
                    "entry": box["data"]["id"],
                }
                if after is None or tuple(key.values()) > tuple(after.values()):
                    yield {**row, "annotations": [box], "pageKey": key}
