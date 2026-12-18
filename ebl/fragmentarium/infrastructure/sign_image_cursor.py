"""Keyset pagination over individual sign images or whole overview clusters."""

from base64 import b64decode, urlsafe_b64encode
import json

from ebl.errors import DataError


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


def page_stages(after: dict | None, overview: bool) -> list[dict]:
    # The unique photo binding plus the annotation ID survives array edits.
    # In the overview all members share one key, even if the centroid changes.
    key = {
        "source": "$fragmentNumber",
        "id": "$mediaId",
        "entry": "$annotations.data.id",
    }
    cluster = {
        "source": "",
        "id": {"$ifNull": ["$script.period", "None"]},
        "entry": "$annotations.pcaClustering.clusterId",
    }
    stages: list[dict] = [
        {"$unwind": "$annotations"},
        {
            "$set": {
                "pageKey": (
                    {"$cond": ["$annotations.pcaClustering", cluster, key]}
                    if overview
                    else key
                )
            }
        },
    ]
    if after is not None:
        stages.append({"$match": {"pageKey": {"$gt": after}}})
    return [
        *stages,
        {
            "$sort": {
                "pageKey": 1,
                "annotations.pcaClustering.isCentroid": -1,
                "_id": 1,
                "annotations.data.id": 1,
            }
        },
        {"$set": {"annotations": ["$annotations"]}},
    ]
