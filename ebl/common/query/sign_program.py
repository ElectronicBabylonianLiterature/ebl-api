from ebl.transliteration.domain.transliteration_query import LinePattern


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
    joined = {"$setUnion": ["$$value.at", "$$value.ends"]}
    branches = {
        "begin": {"at": "$$value.at", "start": "$$value.at", "ends": []},
        "or": {"at": "$$value.start", "start": "$$value.start", "ends": joined},
        "end": {"at": joined},
    }
    program = []
    for step in pattern:
        if step.is_variant:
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


def matches_sign_line(pattern: LinePattern, line: dict) -> dict:
    if not pattern or (
        not any(step.op == "begin" for step in pattern)
        and any(step.is_variant for step in pattern)
    ):
        return {"$literal": False}
    if len(pattern) == 1 and pattern[0].op == "sign":
        separated = {"$replaceAll": {"input": line, "find": " ", "replacement": "/"}}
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
    if all(step.op in ("any", "plus") for step in pattern):
        return {"$gte": [{"$size": tokens}, len(pattern)]}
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
