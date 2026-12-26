from typing import Any

LEMMA_SEARCH_LIMIT = 15


def _create_substring_expression(query: str, input_: Any) -> dict:
    return {
        "$eq": [
            {
                "$substrCP": [
                    {
                        "$reduce": {
                            "input": input_,
                            "initialValue": "",
                            "in": {"$concat": ["$$value", "$$this", " "]},
                        }
                    },
                    0,
                    len(query),
                ]
            },
            query,
        ]
    }


def create_lemma_search_pipeline(query: str) -> list[dict]:
    current = _create_substring_expression(query, "$lemma")
    forms = {
        "$anyElementTrue": {
            "$map": {
                "input": {
                    "$filter": {
                        "input": {"$ifNull": ["$forms", []]},
                        "as": "candidate",
                        "cond": {"$ne": ["$$candidate.isGhostWord", True]},
                    }
                },
                "as": "form",
                "in": _create_substring_expression(query, "$$form.lemma"),
            }
        }
    }
    legacy = {
        "$cond": [
            {"$eq": [{"$type": "$legacyLemma"}, "string"]},
            _create_substring_expression(query, ["$legacyLemma"]),
            False,
        ]
    }
    return [
        {
            "$match": {
                "isGhostWord": {"$ne": True},
                "$or": [{"$expr": match} for match in (current, forms, legacy)],
            }
        },
        {
            "$addFields": {
                "lemmaLength": {
                    "$sum": {
                        "$map": {
                            "input": "$lemma",
                            "as": "part",
                            "in": {"$strLenCP": "$$part"},
                        }
                    }
                },
                "legacyOnly": {"$cond": [{"$or": [current, forms]}, 0, 1]},
            }
        },
        {"$sort": {"legacyOnly": 1, "lemmaLength": 1, "_id": 1}},
        {"$limit": LEMMA_SEARCH_LIMIT},
        {"$project": {"lemmaLength": 0, "legacyOnly": 0}},
    ]
