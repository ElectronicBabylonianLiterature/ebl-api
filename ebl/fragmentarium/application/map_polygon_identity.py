import re
import unicodedata


def contains_control_character(value: str) -> bool:
    return any(unicodedata.category(character) == "Cc" for character in value)


def slugify(name: str) -> str:
    decomposed = unicodedata.normalize("NFKD", name).casefold()
    ascii_name = "".join(
        character for character in decomposed if not unicodedata.combining(character)
    )
    slug = re.sub(
        r"[^a-z0-9]+",
        "-",
        ascii_name,
    ).strip("-")
    if slug:
        return slug
    return "u" + "-".join(f"{ord(character):04x}" for character in name)


def polygon_id_from_checksum(prefix: str, name: str, checksum: str) -> str:
    return f"{prefix}-{slugify(name)}-{checksum}"


def polygon_match_key(name: str) -> str:
    return re.sub(r"^\d+", "", unicodedata.normalize("NFKC", name).strip())
