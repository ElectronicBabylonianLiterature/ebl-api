from collections.abc import Sequence

import pytest

from ebl.fragmentarium.domain.fragment import Fragment
from ebl.tests.factories.fragment import FragmentFactory
from ebl.transliteration.application.sign_repository import SignRepository
from ebl.transliteration.application.signs_visitor import SignsVisitor
from ebl.transliteration.domain.atf import Atf
from ebl.transliteration.domain.atf_parsers.lark_parser import parse_atf_lark
from ebl.transliteration.domain.sign import Sign
from ebl.transliteration.domain.transliteration_query import TransliterationQuery

LINES_WITH_MA = (
    "2'. [...] GI₆ ana GI₆ u₄-m[a ...]\n"
    "3'. [... k]i-du u ba-ma-t[a ...]\n"
    "6'. [...] x mu ta-ma-tu₂"
)

GET_MATCHING_LINES_DATA = [
    ("KU NU", "1'. [...-ku]-nu-ši [...]"),
    ("U BA MA", "3'. [... k]i-du u ba-ma-t[a ...]"),
    ("GI₆", "2'. [...] GI₆ ana GI₆ u₄-m[a ...]"),
    (
        "GI₆ DIŠ\nU BA MA",
        "2'. [...] GI₆ ana GI₆ u₄-m[a ...]\n3'. [... k]i-du u ba-ma-t[a ...]",
    ),
    (
        "NU IGI\nGI₆ DIŠ",
        "1'. [...-ku]-nu-ši [...]\n2'. [...] GI₆ ana GI₆ u₄-m[a ...]",
    ),
    ("MA", LINES_WITH_MA),
    ("BU", "7'. šu/gid"),
]


@pytest.fixture
def searchable_fragment(
    sign_repository: SignRepository, signs: Sequence[Sign]
) -> Fragment:
    for sign in signs:
        sign_repository.create(sign)
    return FragmentFactory.build(
        text=parse_atf_lark(
            Atf(
                "1'. [...-ku]-nu-ši [...]\n"
                "\n"
                "@obverse\n"
                "2'. [...] GI₆ ana GI₆ u₄-m[a ...]\n"
                "3'. [... k]i-du u ba-ma-t[a ...]\n"
                "6'. [...] x mu ta-ma-tu₂\n"
                "7'. šu/gid"
            )
        ),
        signs="KU ABZ075 ABZ207a\\u002F207b\\u0020X\n"
        "MI DIŠ MI UD MA\n"
        "KI DU ABZ411 BA MA TA\n"
        "X MU TA MA UD\n"
        "ŠU/BU",
    )


@pytest.mark.parametrize("string,expected", GET_MATCHING_LINES_DATA)
def test_get_matching_lines(
    string: str,
    expected: str,
    searchable_fragment: Fragment,
    sign_repository: SignRepository,
) -> None:
    query = TransliterationQuery(string=string, visitor=SignsVisitor(sign_repository))
    matching_text = searchable_fragment.get_matching_lines(query)
    assert matching_text == parse_atf_lark(expected)


def test_get_matching_lines_merges_overlapping_ma_ta_windows(
    searchable_fragment: Fragment, sign_repository: SignRepository
) -> None:
    query = TransliterationQuery(string="MA\nTA", visitor=SignsVisitor(sign_repository))

    assert query.match(searchable_fragment.signs) == [(1, 3)]
    assert query.match("MA\nMA TA\nMU") == [(0, 1)]
    assert searchable_fragment.get_matching_lines(query) == parse_atf_lark(
        "2'. [...] GI₆ ana GI₆ u₄-m[a ...]\n"
        "3'. [... k]i-du u ba-ma-t[a ...]\n"
        "6'. [...] x mu ta-ma-tu₂"
    )
