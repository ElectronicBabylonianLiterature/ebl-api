"""MongoDB expressions over canonical sign streams.

$indexOfBytes keeps readings byte-exact under the natural-sort collation.
Only literal data is supplied by the query. No dynamic MongoDB operators.
"""

from typing import Sequence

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


def _contains(value: str | dict, needle: str | dict) -> dict:
    return {"$gte": [{"$indexOfBytes": [value, needle]}, 0]}


def _reading(value: str | dict, sign: str | dict) -> dict:
    return {
        "$or": [
            _contains(value, {"$concat": [boundary, sign, "/"]})
            for boundary in ("/", "|")
        ]
    }


def _advance() -> dict:
    # Consume one sign at each reachable position. A plus consumes one or more
    # positions, so its possible ends form one interval.
    allowed = {
        "$filter": {
            "input": "$$value.at",
            "as": "p",
            "cond": {
                "$cond": [
                    {"$lt": ["$$p", "$$length"]},
                    {
                        "$or": [
                            {"$eq": ["$$this.op", "any"]},
                            _reading(
                                {
                                    "$concat": [
                                        "/",
                                        {"$arrayElemAt": ["$$tokens", "$$p"]},
                                        "/",
                                    ]
                                },
                                "$$this.text",
                            ),
                        ]
                    },
                    False,
                ]
            },
        }
    }
    one = {"$map": {"input": allowed, "as": "p", "in": {"$add": ["$$p", 1]}}}
    plus = {
        "$range": [
            {"$add": [{"$ifNull": [{"$min": "$$value.at"}, "$$length"]}, 1]},
            {"$add": ["$$length", 1]},
        ]
    }
    return {"$cond": [{"$eq": ["$$this.op", "plus"]}, plus, one]}


def _positions(pattern: LinePattern) -> dict:
    # A flat program supports alternatives with unequal lengths without
    # expanding the cross product of multiple choices.
    joined = {"$setUnion": ["$$value.at", "$$value.ends"]}
    branches = {
        "begin": {"at": "$$value.at", "start": "$$value.at", "ends": []},
        "or": {"at": "$$value.start", "start": "$$value.start", "ends": joined},
        "end": {"at": joined},
    }
    program = []
    for step in pattern:
        if step.is_variant:
            # Only this alternative fails. A following "or" can still
            # resume from the positions at the start of the choice.
            branches["never"] = {
                "at": [],
                "start": "$$value.start",
                "ends": "$$value.ends",
            }
            program.append({"op": "never"})
        else:
            program.append(step._asdict())
    return {
        "$reduce": {
            "input": {"$literal": program},
            "initialValue": {"at": {"$range": [0, "$$length"]}},
            "in": {
                "$switch": {
                    "branches": [
                        {"case": {"$eq": ["$$this.op", op]}, "then": state}
                        for op, state in branches.items()
                    ],
                    "default": {
                        "at": _advance(),
                        "start": "$$value.start",
                        "ends": "$$value.ends",
                    },
                }
            },
        }
    }


def _matches(pattern: LinePattern, line: dict) -> dict:
    if not pattern or (
        not any(step.op == "begin" for step in pattern)
        and any(step.is_variant for step in pattern)
    ):
        return {"$literal": False}
    if len(pattern) == 1 and pattern[0].op == "sign":
        separated = {"$replaceAll": {"input": line, "find": " ", "replacement": "/"}}
        # A slash inside a compound must stay within one position.
        if "/" not in pattern[0].text:
            return _reading(
                {"$concat": ["/", separated, "/"]}, {"$literal": pattern[0].text}
            )
    tokens = {
        "$filter": {
            "input": {"$split": [line, " "]},
            "as": "token",
            "cond": {"$gt": [{"$strLenBytes": "$$token"}, 0]},
        }
    }
    return {
        "$let": {
            "vars": {"tokens": tokens},
            "in": {
                "$let": {
                    "vars": {"length": {"$size": "$$tokens"}},
                    "in": {
                        "$let": {
                            "vars": {"result": _positions(pattern)},
                            "in": {"$gt": [{"$size": "$$result.at"}, 0]},
                        }
                    },
                }
            },
        }
    }


def sign_stream(value: str) -> dict:
    """Ignore malformed legacy rows while the write guard is unavailable."""
    return {"$cond": [{"$eq": [{"$type": value}, "string"]}, value, ""]}


def array_or_empty(value: str) -> dict:
    return {"$cond": [{"$isArray": value}, value, []]}


def is_text_line_type(value: str | dict) -> dict:
    # The display collation ignores punctuation. Structural tags must
    # match the exact bytes used by the parser and the in-memory index.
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
    patterns: Sequence[LinePattern | str],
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
        _matches(line, {"$arrayElemAt": ["$$rows", {"$add": ["$$row", i]}]})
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


def matching_stream(
    patterns: Sequence[LinePattern], *, manuscripts: str | None = None
) -> dict:
    """Legacy Corpus chapter list. Each window must stay in one manuscript."""
    if not patterns:
        # The repository can list chapters with a sign stream. The public
        # service returns no results for blank searches before reaching here.
        return {"signs": {"$type": "string"}}
    streams = array_or_empty("$signs")
    starts = matching_starts(patterns, "$$stream")
    if manuscripts:
        # /textsearch can display literary and colophon lines. Each stored
        # stream also has an unplaced suffix, excluded before pagination.
        streams = {"$zip": {"inputs": [streams, array_or_empty(manuscripts)]}}
        unplaced = {
            "$size": {
                "$filter": {
                    "input": array_or_empty("$$manuscript.unplacedLines.lines"),
                    "as": "line",
                    "cond": is_text_line_type("$$line.type"),
                }
            }
        }
        starts = {
            "$let": {
                "vars": {
                    "signs": {"$first": "$$stream"},
                    "manuscript": {"$last": "$$stream"},
                },
                "in": matching_starts(patterns, "$$signs", exclude_tail=unplaced),
            }
        }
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
