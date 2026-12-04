import re
from typing import Dict, List, Union

LOOSE_NUMBER_LISTS = frozenset(["LAK", "ABZ"])
LOOSE_NUMBER = re.compile(r"(\d+)([A-Za-z]?)")


def list_number_query(name: str, number: str) -> Dict[str, Union[str, List[str]]]:
    """An exact match (either prime spelling), or a loose one for LAK and ABZ.

    In LAK and ABZ leading zeros are ignored and a trailing letter matches in
    either case; a number without a letter also finds its lettered variants:
    "93" and "093" find "093", "93a" and "93B", "93A" finds "93a"."""
    loose = LOOSE_NUMBER.fullmatch(number.strip())
    if name in LOOSE_NUMBER_LISTS and loose:
        digits, letter = loose.groups()
        significant = digits.lstrip("0") or "0"
        suffix = f"[{letter.lower()}{letter.upper()}]" if letter else "[A-Za-z]?"
        return {"$regex": f"^0*{significant}{suffix}$"}
    return {"$in": [number.replace("′", "'"), number.replace("'", "′")]}
