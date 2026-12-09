import pytest

from ebl.dictionary.domain.pronunciation import (
    ALLOWED_IPA_CHARACTERS,
    MAX_IPA_LENGTH,
    normalise_ipa,
    pronunciation_key,
    validate_ipa,
)
from ebl.errors import DataError

NORMALISED_IPA_CHARACTERS = set(" .ˈːaeiubdgjklmnpqrstwzxʃʔˤ")


@pytest.mark.parametrize(
    "ipa,expected",
    [
        ("pa.ˈʃaː.ru", "pa.ˈʃaː.ru"),
        ("sˤa.ˈbaː.tu", "sˤa.ˈbaː.tu"),
        ("ˈtˤeː.mu", "ˈtˤeː.mu"),
        ("ra.ˈbuːː", "ra.ˈbuː"),
        ("ʃa.ˈʔaː.lu", "ʃa.ˈʔaː.lu"),
        ("ᵴa.ˈbaː.tu", "sˤa.ˈbaː.tu"),
        ("ˈᵵeː.mu", "ˈtˤeː.mu"),
        ("ˈip.rus a.ˈwiː.lum", "ˈip.rus a.ˈwiː.lum"),
        ("pur.ru.ˈsuːːm", "pur.ru.ˈsuːm"),
    ],
)
def test_normalise_ipa(ipa, expected):
    assert normalise_ipa(ipa) == expected


@pytest.mark.parametrize(
    "ipa,expected",
    [
        ("ʃaš.ˈʃaː.ru", "ʃaʃ.ˈʃaː.ru"),
        ("ˈxaḫ.xu", "ˈxax.xu"),
        ("ˈxah.xu", "ˈxax.xu"),
        ("ˈtˤaṭ.tˤu", "ˈtˤatˤ.tˤu"),
        ("ˈsˤaṣ.sˤu", "ˈsˤasˤ.sˤu"),
        ("ˈʔaʾ.ʔu", "ˈʔaʔ.ʔu"),
        ("ˈʔa'.ʔu", "ˈʔaʔ.ʔu"),
        ("ˈjay.ju", "ˈjaj.ju"),
    ],
)
def test_normalise_second_occurrences_in_a_syllable(ipa, expected):
    assert normalise_ipa(ipa) == expected


@pytest.mark.parametrize("character", sorted(ALLOWED_IPA_CHARACTERS))
def test_every_allowed_character_normalises_to_ipa(character):
    assert set(normalise_ipa(character)) <= NORMALISED_IPA_CHARACTERS


@pytest.mark.parametrize(
    "ipa",
    ["pa.ˈʃaː.ru", "ˈip.rus a.ˈwiː.lum", "a" * MAX_IPA_LENGTH],
)
def test_validate_ipa(ipa):
    assert validate_ipa(ipa) == ipa


@pytest.mark.parametrize(
    "ipa",
    [
        None,
        "",
        "   ",
        "a" * (MAX_IPA_LENGTH + 1),
        "pa]]",
        "-pa",
        "PA",
        "po",
        "pa\n",
        'pa"/><x',
        "pa&amp;",
        "t͡sa",
    ],
)
def test_validate_ipa_rejects_invalid(ipa):
    with pytest.raises(DataError):
        validate_ipa(ipa)


def test_pronunciation_key_depends_on_engine_and_ipa():
    key = pronunciation_key("engine", "pa.ˈʃaː.ru")

    assert len(key) == 64
    assert key == pronunciation_key("engine", "pa.ˈʃaː.ru")
    assert key != pronunciation_key("other engine", "pa.ˈʃaː.ru")
    assert key != pronunciation_key("engine", "pa.ˈʃaː.ri")
