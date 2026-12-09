"""Validation and normalisation of eBL IPA for pronunciation audio.

The IPA comes from the frontend's own conversion
(``transcriptionsToPhoneticSegments(word.lemma,
{ ipaProps: { isPharyngealized: true } })``, the segments' ``.ipa`` joined
with a single space). It is passed to the speech engine as IPA.
"""

import hashlib

from ebl.errors import DataError

MAX_IPA_LENGTH = 200
PRONUNCIATION_CONTENT_TYPE = "audio/mpeg"

# Replacements applied in this order, by plain string replacement. Every
# character not listed here passes through unchanged.
IPA_NORMALISATION: tuple[tuple[str, str], ...] = (
    # The frontend replaces only the first occurrence of a transcription
    # letter in each syllable (JavaScript's String.replace with a string
    # pattern), so a syllable such as "šaš" or "ḫaḫ" keeps its second
    # consonant untransformed ("ʃaš", "xaḫ"). These are not IPA, so they are
    # replaced with what the conversion makes of their first occurrence.
    ("'", "ʔ"),
    ("ʾ", "ʔ"),
    ("y", "j"),
    ("ḫ", "x"),
    ("h", "x"),
    ("š", "ʃ"),
    ("ṣ", "sˤ"),
    ("ṭ", "tˤ"),
    # Overlong vowels are rendered as long vowels.
    ("ːː", "ː"),
    # Non-pharyngealised emphatics are rendered as pharyngealised.
    ("ᵴ", "sˤ"),
    ("ᵵ", "tˤ"),
)

# Every character the frontend's conversion can output, plus the space
# joining the segments.
ALLOWED_IPA_CHARACTERS = frozenset(
    " "  # segment separator
    ".ˈː"  # syllable boundary, stress, length
    "aeiu"  # vowels
    "bdgjklmnpqrstwz"  # consonants passed through unchanged
    "xʃʔˤ"  # converted ḫ/h, š, ʾ/', and pharyngealisation of sˤ, tˤ
    "ᵴᵵ"  # non-pharyngealised ṣ, ṭ
    "'ʾyḫhšṣṭ"  # second occurrences in a syllable (see IPA_NORMALISATION)
)


def validate_ipa(ipa: str | None) -> str:
    if ipa is None or not ipa.strip():
        raise DataError("The query parameter ipa is required.")
    if len(ipa) > MAX_IPA_LENGTH:
        raise DataError(f"ipa must not be longer than {MAX_IPA_LENGTH} characters.")
    invalid = sorted(set(ipa) - ALLOWED_IPA_CHARACTERS)
    if invalid:
        raise DataError(f"ipa contains invalid characters: {''.join(invalid)}")
    return ipa


def normalise_ipa(ipa: str) -> str:
    normalised = ipa
    for source, target in IPA_NORMALISATION:
        normalised = normalised.replace(source, target)
    return normalised


def pronunciation_key(engine: str, ipa: str) -> str:
    return hashlib.sha256(f"{engine}\n{ipa}".encode()).hexdigest()
