def _row_codes(stream: dict) -> dict:
    return {
        "$map": {
            "input": {"$split": [stream, "\n"]},
            "as": "line",
            "in": {
                "$map": {
                    "input": {
                        "$split": [
                            {
                                "$replaceAll": {
                                    "input": "$$line",
                                    "find": " ",
                                    "replacement": "/",
                                }
                            },
                            "/",
                        ]
                    },
                    "as": "reading",
                    "in": {"$last": {"$split": ["$$reading", "|"]}},
                }
            },
        }
    }


def valid_postings(stream: dict, codes: str, postings: str) -> dict:
    """Prove exact coverage without scanning every line for every code.

    Strictly increasing row ordinals and distinct non-empty codes make each
    stored (code, row) pair unique. Every pair must exist in the source.
    Equal cardinalities then rule out missing pairs.
    """
    source_count = {
        "$sum": {
            "$map": {
                "input": "$$rows",
                "as": "row",
                "in": {"$size": {"$setDifference": ["$$row", [""]]}},
            }
        }
    }
    stored_count = {
        "$sum": {
            "$map": {
                "input": postings,
                "as": "hits",
                "in": {"$size": "$$hits"},
            }
        }
    }
    size = {"$size": "$$rows"}
    last = {
        "$reduce": {
            "input": "$$hits",
            "initialValue": -1,
            "in": {
                "$cond": [
                    {
                        "$and": [
                            {"$eq": [{"$type": "$$this"}, "int"]},
                            {"$gt": ["$$this", "$$value"]},
                            {"$lt": ["$$this", size]},
                        ]
                    },
                    {
                        "$cond": [
                            {"$in": ["$$code", {"$arrayElemAt": ["$$rows", "$$this"]}]},
                            "$$this",
                            size,
                        ]
                    },
                    size,
                ]
            },
        }
    }
    valid_lists = {
        "$allElementsTrue": [
            {
                "$map": {
                    "input": {"$range": [0, {"$size": codes}]},
                    "as": "i",
                    "in": {
                        "$let": {
                            "vars": {
                                "hits": {"$arrayElemAt": [postings, "$$i"]},
                                "code": {"$arrayElemAt": [codes, "$$i"]},
                            },
                            "in": {
                                "$and": [
                                    {"$eq": [{"$type": "$$code"}, "string"]},
                                    {"$ne": ["$$code", ""]},
                                    {"$gt": [{"$size": "$$hits"}, 0]},
                                    {"$lt": [last, size]},
                                ]
                            },
                        }
                    },
                }
            },
        ]
    }
    return {
        "$let": {
            "vars": {"rows": _row_codes(stream)},
            "in": {
                "$and": [
                    {"$eq": [{"$size": codes}, {"$size": {"$setUnion": [codes, []]}}]},
                    {"$eq": [{"$size": codes}, {"$size": postings}]},
                    {"$eq": [source_count, stored_count]},
                    valid_lists,
                ]
            },
        }
    }
