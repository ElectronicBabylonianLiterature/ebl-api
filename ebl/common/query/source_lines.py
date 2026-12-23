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


def complete_starts(starts: str | dict, width: int, length: str | dict) -> dict:
    return {
        "$filter": {
            "input": starts,
            "as": "start",
            "cond": {"$lte": [{"$add": ["$$start", width]}, length]},
        }
    }


def _sum_lines(field: str, alias: str, count: dict) -> dict:
    return {
        "$sum": {"$map": {"input": array_or_empty(field), "as": alias, "in": count}}
    }


def text_line_count(field: str) -> dict:
    return {
        "$size": {
            "$filter": {
                "input": array_or_empty(field),
                "as": "line",
                "cond": is_text_line_type("$$line.type"),
            }
        }
    }


def manuscript_length(manuscript: str) -> dict:
    matches = {
        "$and": [
            {"$eq": ["$$entry.manuscriptId", manuscript + ".id"]},
            {"$in": [{"$type": "$$entry.manuscriptId"}, ["int", "long"]]},
            is_text_line_type("$$entry.line.type"),
        ]
    }
    entries = _sum_lines("$$variant.manuscripts", "entry", {"$cond": [matches, 1, 0]})
    variants = _sum_lines("$$line.variants", "variant", entries)
    literary = _sum_lines("$lines", "line", variants)
    return {"$add": [literary, text_line_count(manuscript + ".colophon.lines")]}


def manuscript_has_match(starts: dict, width: int, manuscript: str) -> dict:
    return {
        "$let": {
            "vars": {"starts": starts},
            "in": {
                "$cond": [
                    {"$gt": [{"$size": "$$starts"}, 0]},
                    {
                        "$lte": [
                            {"$add": [{"$arrayElemAt": ["$$starts", 0]}, width]},
                            manuscript_length(manuscript),
                        ]
                    },
                    False,
                ]
            },
        }
    }
