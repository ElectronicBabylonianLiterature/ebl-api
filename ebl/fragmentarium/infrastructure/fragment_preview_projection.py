from typing import Sequence

from ebl.fragmentarium.application.fragment_query_preview import MAX_PREVIEW_LINES


def preview_lines_projection(items: Sequence[dict]) -> dict:
    """Keep structural context and source positions while omitting unused token trees."""
    branches = [
        {
            "case": {"$eq": ["$_id", {"$literal": item["_id"]}]},
            "then": {
                "$literal": sorted(set(item["matchingLines"]))[:MAX_PREVIEW_LINES]
            },
        }
        for item in items
        if item.get("matchingLines")
    ]
    if not branches:
        return {"$literal": []}

    lines = "$text.lines"
    # If an early match points at a marker or a missing line, a later index
    # may fill its preview slot. Return the complete source in that case.
    valid_selection = {
        "$allElementsTrue": [
            {
                "$map": {
                    "input": "$$selected",
                    "as": "index",
                    "in": {
                        "$let": {
                            "vars": {"line": {"$arrayElemAt": [lines, "$$index"]}},
                            "in": {
                                "$and": [
                                    {"$gte": ["$$index", 0]},
                                    {"$eq": ["$$line.type", "TextLine"]},
                                ]
                            },
                        }
                    },
                }
            }
        ]
    }
    compact_lines = {
        "$map": {
            "input": {"$range": [0, {"$size": lines}]},
            "as": "index",
            "in": {
                "$let": {
                    "vars": {"line": {"$arrayElemAt": [lines, "$$index"]}},
                    "in": {
                        "$cond": [
                            {
                                "$or": [
                                    {"$in": ["$$index", "$$selected"]},
                                    {"$ne": ["$$line.type", "TextLine"]},
                                ]
                            },
                            "$$line",
                            {"type": "TextLine"},
                        ]
                    },
                }
            },
        }
    }
    return {
        "$cond": [
            {"$isArray": lines},
            {
                "$let": {
                    "vars": {
                        "selected": {"$switch": {"branches": branches, "default": []}}
                    },
                    "in": {"$cond": [valid_selection, compact_lines, lines]},
                }
            },
            lines,
        ]
    }
