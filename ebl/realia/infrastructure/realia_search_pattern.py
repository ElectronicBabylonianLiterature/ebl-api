import re

import attr

from ebl.common.query.query_collation import CollatedFieldQuery, DataType

DATA_TYPE: DataType = "realia"
COLLATED_FIELD = "_id"
OPTIONAL_SIGNS = "“”„ʾ‘’'"
OPTIONAL_SIGNS_PATTERN = f"[{OPTIONAL_SIGNS}]*"
WITHOUT_OPTIONAL_SIGNS = str.maketrans("", "", OPTIONAL_SIGNS)


def _collated(character: str) -> str:
    return CollatedFieldQuery(character, COLLATED_FIELD, DATA_TYPE).value or re.escape(
        character
    )


@attr.s(frozen=True, auto_attribs=True)
class RealiaSearchPattern:
    regex: str
    options: str

    @classmethod
    def from_query(cls, query: str) -> "RealiaSearchPattern":
        field_query = CollatedFieldQuery(
            query.translate(WITHOUT_OPTIONAL_SIGNS).strip(), COLLATED_FIELD, DATA_TYPE
        )
        characters = field_query.string if field_query.string.strip() else ""
        character_pattern = _collated if field_query.use_collations else re.escape
        return cls(
            OPTIONAL_SIGNS_PATTERN.join(
                character_pattern(character) for character in characters
            ),
            "i" if field_query.use_collations else "",
        )
