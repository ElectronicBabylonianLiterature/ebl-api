"""Resolve only plain ATF readings. Re-read candidates on every compilation."""

import re
from collections import defaultdict

from marshmallow import ValidationError

from ebl.transliteration.application.sign_repository import SignRepository
from ebl.transliteration.domain.standardization import Standardization, is_splittable
from ebl.transliteration.domain.transliteration_query import Step

_READING = re.compile(r"([aāâbdeēêfgĝhiīîyklmnpqrsṣštṭuūûwzḫ]+)([₀-₉]*)")
_DIGITS = str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")


def compile_readings(repository: SignRepository, query: str) -> dict[str, Step]:
    requested = {}
    for word in re.split(r"[\s?*\[\]|]+", query):
        match = _READING.fullmatch(word)
        if not match:
            continue
        base, digits = match.groups()
        if len(digits) > 3 or digits.startswith("₀") or digits == "₁":
            continue
        requested[base, int(digits.translate(_DIGITS) or "1")] = word
    if not requested:
        return {}

    # Keep MongoDB's numeric equality semantics before ValueSchema can coerce
    # a legacy string or truncate a fractional subscript to an integer.
    subscripts = sorted({key[1] for key in requested})
    # A single indexed lookup also detects ambiguity after edits and imports.
    try:
        signs = repository.find_many(
            {
                "values": {
                    "$elemMatch": {
                        "value": {"$in": sorted({key[0] for key in requested})},
                        "subIndex": {"$in": subscripts},
                    }
                }
            },
            projection={
                "values": {
                    "$filter": {
                        "input": "$values",
                        "as": "reading",
                        "cond": {"$in": ["$$reading.subIndex", subscripts]},
                    }
                },
                "lists": 1,
                "unicode": 1,
            },
        )
    except ValidationError:
        # A malformed record for a different subscript can share this base.
        return {}
    candidates: dict = defaultdict(dict)
    for sign in signs:
        for value in sign.values:
            word = requested.get((value.value, value.sub_index))
            if word:
                candidates[word][sign.name] = sign
    result = {}
    for word, options in candidates.items():
        if len(options) == 1:
            sign = next(iter(options.values()))
            if not is_splittable(sign.name):
                result[word] = Step("sign", Standardization.of_sign(sign).deep)
    return result
