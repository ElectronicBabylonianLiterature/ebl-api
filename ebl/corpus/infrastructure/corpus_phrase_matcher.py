from typing import Sequence

PHRASE_SEPARATORS = [
    "Caesura",
    "MetricalFootSeparator",
    "EgyptianMetricalFeetSeparator",
    "LineBreak",
    "Divider",
    "LanguageShift",
    "Tabulation",
    "Column",
    "CommentaryProtocol",
]


def _stream_matches_phrase(pattern: Sequence[str], stream: str) -> dict:
    positions = {
        "$map": {
            "input": {
                "$filter": {
                    "input": {"$cond": [{"$isArray": stream}, stream, []]},
                    "as": "token",
                    "cond": {"$not": [{"$in": ["$$token.type", PHRASE_SEPARATORS]}]},
                }
            },
            "as": "token",
            "in": {
                "$cond": [
                    {"$isArray": "$$token.uniqueLemma"},
                    "$$token.uniqueLemma",
                    [],
                ]
            },
        }
    }
    windows = {
        "$map": {
            "input": {
                "$range": [
                    0,
                    {
                        "$subtract": [
                            {"$size": "$$positions"},
                            len(pattern) - 1,
                        ]
                    },
                ]
            },
            "as": "start",
            "in": {
                "$and": [
                    {
                        "$in": [
                            {"$literal": lemma},
                            {
                                "$arrayElemAt": [
                                    "$$positions",
                                    {"$add": ["$$start", pattern_index]},
                                ]
                            },
                        ]
                    }
                    for pattern_index, lemma in enumerate(pattern)
                ]
            },
        }
    }
    return {
        "$let": {
            "vars": {"positions": positions},
            "in": {"$anyElementTrue": [windows]},
        }
    }


def phrase_matches_variant(pattern: Sequence[str]) -> dict:
    manuscripts = "$variants.manuscripts"
    manuscript_matches = {
        "$map": {
            "input": {"$cond": [{"$isArray": manuscripts}, manuscripts, []]},
            "as": "manuscript",
            "in": _stream_matches_phrase(pattern, "$$manuscript.line.content"),
        }
    }
    return {
        "$or": [
            _stream_matches_phrase(pattern, "$variants.reconstruction"),
            {"$anyElementTrue": [manuscript_matches]},
        ]
    }
