"""MongoDB expressions over canonical sign streams.

$indexOfBytes keeps readings byte-exact under the natural-sort collation.
Only literal data is supplied by the query. No dynamic MongoDB operators.
"""

from typing import Sequence

from ebl.common.query.sign_program import matches_sign_line

from ebl.transliteration.domain.transliteration_query import LinePattern, as_pattern


def mandatory_signs(lines: Sequence[LinePattern]) -> list[str]:
    """Only unconditional terms are safe to require at document scope."""
    result = []
    for line in lines:
        in_choice = False
        for step in line:
            if step.op in ("begin", "end"):
                in_choice = step.op == "begin"
            elif not in_choice and step.op == "sign" and step.text:
                result.append(step.text)
    return list(dict.fromkeys(result))


def sign_stream(value: str) -> dict:
    """Ignore malformed legacy rows while the write guard is unavailable."""
    return {"$cond": [{"$eq": [{"$type": value}, "string"]}, value, ""]}


def array_or_empty(value: str) -> dict:
    return {"$cond": [{"$isArray": value}, value, []]}


def is_text_line_type(value: str | dict) -> dict:
    return {
        "$cond": [
            {"$eq": [{"$type": value}, "string"]},
            {
                "$and": [
                    {"$eq": [{"$strLenBytes": value}, len("TextLine")]},
                    {"$eq": [{"$indexOfBytes": [value, "TextLine"]}, 0]},
                ]
            },
            False,
        ]
    }


def matching_starts(
    patterns: Sequence[LinePattern] | Sequence[str],
    stream: str,
    *,
    candidate_rows: dict | None = None,
    exclude_tail: dict | None = None,
) -> dict:
    """Find every matching window start, including overlapping windows."""
    if not patterns:
        return {"$literal": []}
    lines = [as_pattern(p) for p in patterns]
    stop = {"$subtract": [{"$size": "$$rows"}, len(lines) - 1]}
    if exclude_tail is not None:
        stop = {"$subtract": [stop, exclude_tail]}
    rows = (
        {
            "$filter": {
                "input": candidate_rows,
                "as": "n",
                "cond": {"$lt": ["$$n", stop]},
            }
        }
        if candidate_rows is not None
        else {"$range": [0, stop]}
    )
    checks = [
        matches_sign_line(line, {"$arrayElemAt": ["$$rows", {"$add": ["$$row", i]}]})
        for i, line in enumerate(lines)
    ]
    return {
        "$let": {
            "vars": {"rows": {"$split": [sign_stream(stream), "\n"]}},
            "in": {
                "$filter": {
                    "input": rows,
                    "as": "row",
                    "cond": {"$and": checks},
                }
            },
        }
    }


def expanded_rows(starts: str | dict, width: int) -> str | dict:
    if width == 1:
        return starts
    return {
        "$let": {
            "vars": {"starts": starts},
            "in": {
                "$map": {
                    "input": {
                        "$range": [0, {"$multiply": [{"$size": "$$starts"}, width]}]
                    },
                    "as": "offset",
                    "in": {
                        "$add": [
                            {
                                "$arrayElemAt": [
                                    "$$starts",
                                    {"$toInt": {"$divide": ["$$offset", width]}},
                                ]
                            },
                            {"$mod": ["$$offset", width]},
                        ]
                    },
                }
            },
        }
    }


def paired_streams(manuscripts: str, streams: str, *, id_only: bool = False) -> dict:
    manuscript = {"$arrayElemAt": ["$$manuscripts", "$$index"]}

    return {
        "$let": {
            "vars": {
                "manuscripts": array_or_empty(manuscripts),
                "streams": array_or_empty(streams),
            },
            "in": {
                "$map": {
                    "input": {
                        "$range": [
                            0,
                            {
                                "$min": [
                                    {"$size": "$$streams"},
                                    {"$size": "$$manuscripts"},
                                ]
                            },
                        ]
                    },
                    "as": "index",
                    "in": {
                        "signs": {"$arrayElemAt": ["$$streams", "$$index"]},
                        **(
                            {
                                "manuscriptId": {
                                    "$let": {
                                        "vars": {"item": manuscript},
                                        "in": "$$item.id",
                                    }
                                }
                            }
                            if id_only
                            else {"manuscript": manuscript}
                        ),
                    },
                }
            },
        }
    }


def matching_stream(
    patterns: Sequence[LinePattern], *, manuscripts: str | None = None
) -> dict:
    """Legacy Corpus chapter list. Each window must stay in one manuscript."""
    if not patterns:
        return {"signs": {"$type": "string"}}
    streams = array_or_empty("$signs")
    starts = matching_starts(patterns, "$$stream")
    if manuscripts:
        streams = paired_streams(manuscripts, "$signs")
        unplaced = {
            "$size": {
                "$filter": {
                    "input": array_or_empty("$$stream.manuscript.unplacedLines.lines"),
                    "as": "line",
                    "cond": is_text_line_type("$$line.type"),
                }
            }
        }
        starts = matching_starts(patterns, "$$stream.signs", exclude_tail=unplaced)
    return {
        "$expr": {
            "$anyElementTrue": [
                {
                    "$map": {
                        "input": streams,
                        "as": "stream",
                        "in": {"$gt": [{"$size": starts}, 0]},
                    }
                }
            ]
        }
    }


def has_sign_data(field: str) -> dict:
    """Sign export endpoints accept either a stream or manuscript streams."""
    value = "$" + field
    return {
        "$expr": {
            "$anyElementTrue": [
                {
                    "$map": {
                        "input": {"$cond": [{"$isArray": value}, value, [value]]},
                        "as": "s",
                        "in": {
                            "$cond": [
                                {"$eq": [{"$type": "$$s"}, "string"]},
                                {
                                    "$gt": [
                                        {
                                            "$strLenBytes": {
                                                "$trim": {"input": "$$s", "chars": "\n"}
                                            }
                                        },
                                        0,
                                    ]
                                },
                                False,
                            ]
                        },
                    }
                }
            ]
        }
    }
