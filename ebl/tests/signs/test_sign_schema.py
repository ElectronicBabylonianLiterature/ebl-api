from ebl.signs.infrastructure.sign_schemas import (
    SignSchema,
    LogogramSchema,
    SortKeysSchema,
    FosseySchema,
    SignDtoSchema,
)
from ebl.transliteration.domain.atf import Atf
from ebl.transliteration.domain.sign import (
    Sign,
    Logogram,
    Fossey,
    FosseyKing,
    Value,
    SignName,
    SortKeys,
    SignListRecord,
)
from ebl.transliteration.domain.museum_number import MuseumNumber
from ebl.transliteration.application.museum_number_schema import MuseumNumberSchema


def test_logogram_schema():
    data = {
        "logogram": "AŠ-IKU",
        "atf": "AŠ-IKU",
        "wordId": ["ikû I"],
        "schrammLogogramme": "AŠ-IKU; *iku* (Deich); ZL 290 (Lit.)",
        "unicode": "",
    }
    logogram = Logogram(
        "AŠ-IKU", Atf("AŠ-IKU"), ("ikû I",), "AŠ-IKU; *iku* (Deich); ZL 290 (Lit.)"
    )

    assert LogogramSchema().load(data) == logogram
    assert LogogramSchema().dump(logogram) == data


def test_fossey_schema() -> None:
    data = {
        "page": 405,
        "number": 25728,
        "suffix": "B",
        "reference": "Mai: MDP, VI, 11.I, 11",
        "museumNumber": MuseumNumberSchema().dump(MuseumNumber.of("K.4562")),
        "sign": "M15,21.7c-0.1-0.1-0.2-0.4-0.2-0.8c-0.1-1-0.1-1.2-0.5-1.3c-0.2",
        "king": {"orderGlobal": 104.0, "isUncertain": False},
        "isCf": False,
    }
    fossey = Fossey(
        page=405,
        number=25728,
        suffix="B",
        reference="Mai: MDP, VI, 11.I, 11",
        museum_number=MuseumNumber.of("K.4562"),
        sign="M15,21.7c-0.1-0.1-0.2-0.4-0.2-0.8c-0.1-1-0.1-1.2-0.5-1.3c-0.2",
        king=FosseyKing(104),
    )

    assert FosseySchema().load(data) == fossey
    assert FosseySchema().dump(fossey) == data


def test_fossey_schema_cf() -> None:
    data = {
        "page": 12,
        "number": 345,
        "suffix": "",
        "reference": "",
        "museumNumber": None,
        "sign": "",
        "isCf": True,
    }
    fossey = Fossey(page=12, number=345, is_cf=True)

    assert FosseySchema().load(data) == fossey
    assert FosseySchema().dump(fossey) == {**data, "king": None}


def test_fossey_schema_ignores_the_removed_fields() -> None:
    data = {
        "page": 405,
        "number": 25728,
        "suffix": "B",
        "reference": "Mai: MDP, VI, 11.I, 11",
        "newEdition": "Paulus AOAT 50, 981",
        "secondaryLiterature": "NABU 1997/1",
        "cdliNumber": "P123456",
        "museumNumber": None,
        "externalProject": "dcclt",
        "notes": "Das Zeichen ist eigentlich ZA₇",
        "transliteration": "me-luḫ-ḫa",
        "sign": "M15,21.7c",
    }
    fossey = Fossey(
        page=405,
        number=25728,
        suffix="B",
        reference="Mai: MDP, VI, 11.I, 11",
        sign="M15,21.7c",
    )

    assert FosseySchema().load(data) == fossey
    dumped = FosseySchema().dump(fossey)
    for removed in (
        "newEdition",
        "secondaryLiterature",
        "notes",
        "transliteration",
        "cdliNumber",
        "externalProject",
    ):
        assert removed not in dumped


def test_fossey_schema_without_king_ignores_the_old_date() -> None:
    data = {
        "page": 0,
        "number": 1,
        "suffix": "",
        "reference": "",
        "cdliNumber": "",
        "museumNumber": None,
        "externalProject": "",
        "sign": "",
        "date": "Šulgi, 2093-2046 BCE",
    }

    assert FosseySchema().load(data) == Fossey(number=1)


def test_sort_keys_schema():
    data = {
        "neoAssyrianOnset": [1, 2],
        "neoBabylonianOnset": [1, 2],
        "neoAssyrianOffset": [1, 2],
        "neoBabylonianOffset": [1, 2],
    }
    sortKeys = SortKeys(
        [1, 2],
        [1, 2],
        [1, 2],
        [1, 2],
    )

    assert SortKeysSchema().load(data) == sortKeys
    assert SortKeysSchema().dump(sortKeys) == data


def test_sign_schema():
    data = {
        "_id": "KUR",
        "lists": [{"name": "ABZ", "number": "03+53"}],
        "values": [{"value": "kur", "subIndex": 3}, {"value": "ruk"}],
        "unicode": [],
        "mesZl": "",
        "LaBaSi": "",
        "reverseOrder": "",
        "logograms": [],
        "fossey": [],
    }
    sign = Sign(
        SignName("KUR"),
        (SignListRecord("ABZ", "03+53"),),
        (Value("kur", 3), Value("ruk")),
    )
    assert SignSchema().dump(sign) == data
    assert SignSchema().load(data) == sign


def test_sign_dto_schema():
    sign = Sign(
        SignName("KUR"),
        (SignListRecord("ABZ", "03+53"),),
        (Value("kur", 3), Value("ruk")),
    )
    expected = {
        "name": "KUR",
        "lists": [{"name": "ABZ", "number": "03+53"}],
        "values": [{"value": "kur", "subIndex": 3}, {"value": "ruk"}],
        "mesZl": "",
        "LaBaSi": "",
        "reverseOrder": "",
        "unicode": [],
        "logograms": [],
        "fossey": [],
    }
    assert SignDtoSchema().dump(sign) == expected
