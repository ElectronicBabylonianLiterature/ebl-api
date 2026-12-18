"""Resolve only plain ATF readings. Re-read candidates on every compilation."""

import re
from collections import defaultdict
from typing import Iterable

from marshmallow import ValidationError

from ebl.transliteration.application.sign_repository import SignRepository
from ebl.transliteration.domain.sign import Sign
from ebl.transliteration.domain.standardization import Standardization, is_splittable
from ebl.transliteration.domain.transliteration_query import Step

_READING = re.compile(r"([aāâbdeēêfgĝhiīîyklmnpqrsṣštṭuūûwzḫ]+)([₀-₉]*)")
_DIGITS = str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")


def _plain_readings(segment: str) -> dict[tuple[str, int], str]:
    requested = {}
    for word in segment.strip(" -.\t").split(" "):
        match = _READING.fullmatch(word)
        if not match:
            return {}
        base, digits = match.groups()
        if len(digits) > 3 or digits.startswith("₀") or digits == "₁":
            return {}
        requested[base, int(digits.translate(_DIGITS) or "1")] = word
    return requested


def compile_readings(repository: SignRepository, query: str) -> dict[str, Step]:
    requested = {}
    for segment in re.split(r"[\r\n?*\[\]|]+", query):
        requested.update(_plain_readings(segment))
    if not requested:
        return {}

    subscripts = sorted({key[1] for key in requested})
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
        return {}
    return _resolved_readings(requested, signs)


def _resolved_readings(
    requested: dict[tuple[str, int], str], signs: Iterable[Sign]
) -> dict[str, Step]:
    candidates: dict = defaultdict(dict)
    for sign in signs:
        for value in sign.values:
            if value.sub_index is None:
                continue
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
