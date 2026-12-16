from enum import Enum
import re
from typing import Iterable, Type, TypeVar

OPEN = True
RESTRICTED = False

S = TypeVar("S", bound="ScopeItem")


class ScopeItem(Enum):
    def __init__(self, scope_string: str, is_open=True):
        prefix, name, suffix = self._parse_scope_string(scope_string)
        self.prefix = prefix
        self.scope_name = name
        self.suffix = suffix
        self.is_open = is_open

    @classmethod
    def from_string(cls: Type[S], scope_string: str) -> S:
        parsed_prefix, parsed_name, parsed_suffix = cls._parse_scope_string(
            scope_string
        )
        try:
            return next(
                enum
                for enum in cls
                if enum.prefix == parsed_prefix
                and enum.scope_name == parsed_name
                and parsed_suffix in [enum.suffix, ""]
            )
        except StopIteration:
            raise ValueError(f"Unknown scope: {scope_string}")

    @staticmethod
    def _parse_scope_string(scope_string: str):
        if match := re.match("([^:]+):([^-]+)(?:-(.+))?", scope_string):
            return match[1], match[2], match[3] or ""
        else:
            raise ValueError(f"Unexpected scope format: {scope_string!r}")

    @property
    def is_fragment_read_scope(self) -> bool:
        return self.prefix == "read" and self.suffix == "fragments"

    @property
    def is_restricted(self) -> bool:
        return not self.is_open

    def __str__(self):
        suffix_string = f"-{self.suffix}" if self.suffix else ""
        return f"{self.prefix}:{self.scope_name}{suffix_string}"


class Scope(ScopeItem):
    READ_CAIC_FRAGMENTS = ("read:CAIC-fragments", RESTRICTED)
    READ_ITALIANNINEVEH_FRAGMENTS = ("read:ITALIANNINEVEH-fragments", RESTRICTED)
    READ_SIPPARLIBRARY_FRAGMENTS = ("read:SIPPARLIBRARY-fragments", RESTRICTED)
    READ_SIPPARISTANBUL_FRAGMENTS = ("read:SIPPARISTANBUL-fragments", RESTRICTED)
    READ_COPENHAGEN_FRAGMENTS = ("read:COPENHAGEN-fragments", RESTRICTED)
    READ_URUKLBU_FRAGMENTS = ("read:URUKLBU-fragments", RESTRICTED)
    READ_ARNAUD_MEDIA = ("read:ARNAUD-media", RESTRICTED)
    READ_ARG_FOLIOS = ("read:ARG-folios", RESTRICTED)
    READ_ARGC_FOLIOS = ("read:ARGC-folios", OPEN)
    READ_EVW_FOLIOS = ("read:EVW-folios", RESTRICTED)
    READ_ILF_FOLIOS = ("read:ILF-folios", RESTRICTED)
    READ_HHF_FOLIOS = ("read:HHF-folios", OPEN)
    READ_JNP_FOLIOS = ("read:JNP-folios", RESTRICTED)
    READ_MJG_FOLIOS = ("read:MJG-folios", RESTRICTED)
    READ_SJL_FOLIOS = ("read:SJL-folios", OPEN)
    READ_SP_FOLIOS = ("read:SP-folios", RESTRICTED)
    READ_UG_FOLIOS = ("read:UG-folios", RESTRICTED)
    READ_USK_FOLIOS = ("read:USK-folios", RESTRICTED)
    READ_WRM_FOLIOS = ("read:WRM-folios", RESTRICTED)
    READ_AKG_FOLIOS = ("read:AKG-folios", OPEN)
    READ_CB_FOLIOS = ("read:CB-folios", OPEN)
    READ_EL_FOLIOS = ("read:EL-folios", OPEN)
    READ_ER_FOLIOS = ("read:ER-folios", OPEN)
    READ_FWG_FOLIOS = ("read:FWG-folios", OPEN)
    READ_GS_FOLIOS = ("read:GS-folios", OPEN)
    READ_JA_FOLIOS = ("read:JA-folios", OPEN)
    READ_JLP_FOLIOS = ("read:JLP-folios", RESTRICTED)
    READ_JS_FOLIOS = ("read:JS-folios", OPEN)
    READ_LV_FOLIOS = ("read:LV-folios", OPEN)
    READ_RB_FOLIOS = ("read:RB-folios", OPEN)
    READ_VAM_FOLIOS = ("read:VAM-folios", OPEN)
    READ_WGL_FOLIOS = ("read:WGL-folios", OPEN)
    READ_BIBLIOGRAPHY = ("read:bibliography", OPEN)
    CHECK_BIBLIOGRAPHY_DUPLICATES = ("check:bibliography_duplicates", RESTRICTED)
    EXPORT_BIBLIOGRAPHY = ("export:bibliography", RESTRICTED)
    ANNOTATE_FRAGMENTS = ("annotate:fragments", RESTRICTED)
    CREATE_TEXTS = ("create:texts", RESTRICTED)
    LEMMATIZE_FRAGMENTS = ("lemmatize:fragments", RESTRICTED)
    CREATE_PROPER_NOUNS = ("create:proper_nouns", RESTRICTED)
    TRANSLITERATE_FRAGMENTS = ("transliterate:fragments", RESTRICTED)
    WRITE_BIBLIOGRAPHY = ("write:bibliography", RESTRICTED)
    ADMIN_BIBLIOGRAPHY = ("admin:bibliography", RESTRICTED)
    WRITE_TEXTS = ("write:texts", RESTRICTED)
    READ_WORDS = ("read:words", OPEN)
    READ_SUMERIAN_LEX = ("read:sumerian-lex", RESTRICTED)
    READ_MESZL_KAP2 = ("read:meszl-kap2", RESTRICTED)
    READ_TEXTS = ("read:texts", OPEN)
    WRITE_WORDS = ("write:words", RESTRICTED)


def fragment_read_scopes(scopes: Iterable[Scope]) -> list[Scope]:
    checked = list(scopes)
    if invalid := [scope for scope in checked if not scope.is_fragment_read_scope]:
        raise ValueError(
            "Not a fragment read scope: " + ", ".join(str(scope) for scope in invalid)
        )
    return checked
