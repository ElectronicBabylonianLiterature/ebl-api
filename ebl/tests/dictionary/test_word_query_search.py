import falcon
import pytest

from ebl.dictionary.domain.word_query import MAX_PAGE_SIZE


def make_word(lemma: str, homonym: str = "I", **fields) -> dict:
    return {
        "_id": f"{lemma} {homonym}",
        "lemma": lemma.split(" "),
        "legacyLemma": lemma,
        "homonym": homonym,
        "attested": True,
        "guideWord": lemma,
        "pos": ["N"],
        "namedEntityTags": [],
        "forms": [],
        "derived": [],
        "derivedFrom": None,
        "meaning": "",
        "amplifiedMeanings": [],
        "roots": [],
        "origin": ["CDA"],
        **fields,
    }


def amplified(meaning: str, vowels: list[str]) -> dict:
    return {
        "key": "G",
        "meaning": meaning,
        "vowels": [{"value": vowels, "alternatives": []}],
        "entries": [{"meaning": 'OB "sell"', "vowels": []}],
    }


WORDS = [
    make_word(
        "šarru",
        guideWord="king",
        meaning='"king" of a country',
        forms=[{"lemma": ["šarrum"], "attested": True, "notes": []}, "odd"],
        references=[{"id": "RN1"}, {"id": "RN2"}],
        lad=[{"id": "LAD1", "lemma": "šarru", "meaning": "king"}],
    ),
    make_word("andaš", guideWord="king", meaning='"king" jB lex.'),
    make_word(
        "šarrūtu",
        guideWord="kingship",
        derivedFrom={"lemma": ["šarru"], "homonym": "I", "notes": []},
        nominalPattern={"pattern": "pars", "ending": "ūt"},
    ),
    make_word("Šarratum", namedEntityTags=["DN"], pos=[], origin=["ORACC_SAAO"]),
    make_word(
        "pašāru",
        guideWord="release",
        pos=["V"],
        roots=["pšr"],
        amplifiedMeanings=[amplified('"free" the king', ["a", "u"])],
        nominalPattern={"pattern": "parās"},
        origin=["CDA_ADDENDA"],
    ),
    make_word(
        "adrūtu",
        guideWord="darkness",
        origin=["EBL", "SAD"],
        supplementsAkkadianDictionaries="**1.** eclipse  of the\nmoon " + "x " * 400,
    ),
    make_word("ana", guideWord="to", pos=["PRP"], origin="AFO_REGISTER"),
    make_word("banû", guideWord="to be good", pos=["AJ", "V"]),
    make_word(
        "padallu",
        guideWord="ring",
        pos=[],
        origin=[],
        dal=[{"id": "PN1", "lemma": "padallu", "translation": "“ring”"}],
    ),
]


@pytest.fixture
def words(database) -> None:
    database["words"].insert_many(WORDS)


@pytest.fixture
def search(client, words):
    def search_(**params) -> dict:
        result = client.simulate_get("/words/search", params=params)
        assert result.status == falcon.HTTP_OK
        return result.json

    return search_


def ids(result: dict) -> list[str]:
    return [item["_id"] for item in result["items"]]


def test_short_record(search) -> None:
    assert search(word='"šarru"') == {
        "items": [
            {
                "_id": "šarru I",
                "lemma": ["šarru"],
                "homonym": "I",
                "attested": True,
                "guideWord": "king",
                "pos": ["N"],
                "namedEntityTags": [],
                "forms": [{"lemma": ["šarrum"], "attested": True}],
                "derivedFrom": None,
                "derived": [],
                "sources": ["CDA", "LAD", "INDEX"],
                "referenceCount": 2,
                "definition": {"source": "CDA", "text": '"king" of a country'},
            }
        ],
        "total": 1,
        "properNouns": 0,
        "onlyFromEbla": 0,
    }


def test_proper_nouns_are_counted_and_left_out(search) -> None:
    result = search(word="šarr")

    assert ids(result) == ["šarru I", "šarrūtu I"]
    assert (result["total"], result["properNouns"]) == (2, 1)


def test_proper_nouns_on_request(search) -> None:
    assert ids(search(word="šarr", pos=["N", "PROPER_NOUN"])) == [
        "Šarratum I",
        "šarru I",
        "šarrūtu I",
    ]
    assert ids(search(pos="PROPER_NOUN")) == ["Šarratum I"]


@pytest.mark.parametrize(
    "params,expected",
    [
        ({"word": "sarru"}, ["šarru I", "šarrūtu I"]),
        ({"word": "sarrum"}, ["šarru I"]),
        ({"word": "ša*tu"}, ["šarrūtu I"]),
        ({"word": '"sarru"'}, []),
        ({"meaning": "king"}, ["šarru I", "andaš I", "pašāru I"]),
        ({"meaning": "King*"}, ["šarru I", "andaš I", "šarrūtu I", "pašāru I"]),
        ({"meaning": '"King"'}, []),
        ({"meaning": "sell"}, ["pašāru I"]),
        ({"meaning": "good"}, ["banû I"]),
        ({"meaning": "eclipse"}, ["adrūtu I"]),
        ({"root": "psr"}, ["pašāru I"]),
        ({"root": "ps"}, []),
        ({"vowelClass": ["a/u", "i/i"]}, ["pašāru I"]),
        ({"vowelClass": "i/i"}, []),
        ({"pattern": "pars"}, ["šarrūtu I"]),
        ({"ending": "ūt"}, ["šarrūtu I"]),
        ({"ending": "-"}, ["pašāru I"]),
        ({"pattern": "pars", "ending": "-"}, []),
        ({"pos": "V"}, ["banû I", "pašāru I"]),
        ({"pos": "OTHER"}, ["ana I", "padallu I"]),
        ({"source": "CDA", "pos": "V"}, ["banû I", "pašāru I"]),
        ({"source": "LAD"}, ["šarru I"]),
        ({"source": "INDEX"}, ["šarru I"]),
        ({"source": "DAL"}, ["padallu I"]),
        ({"source": "AFO_REGISTER"}, ["ana I"]),
        ({"source": ["EBL", "SAD"]}, ["adrūtu I"]),
        ({"source": "ORACC"}, []),
    ],
)
def test_filters(params, expected, search) -> None:
    assert ids(search(**params)) == expected


def test_pages(search) -> None:
    everything = ids(search())
    first, second = search(limit=3), search(limit=3, offset=3)

    assert len(everything) == len(WORDS) - 1
    assert first["total"] == second["total"] == len(everything)
    assert ids(first) + ids(second) == everything[:6]


def test_definitions(search) -> None:
    definitions = {item["_id"]: item["definition"] for item in search()["items"]}

    assert definitions["pašāru I"] == {
        "source": "CDA",
        "text": '**G** "free" the king **1.** OB "sell"',
    }
    assert definitions["adrūtu I"]["source"] == "SAD"
    assert definitions["adrūtu I"]["text"].startswith("**1.** eclipse of the moon")
    assert definitions["adrūtu I"]["text"].endswith(" x …")
    assert definitions["padallu I"] is None
    assert definitions["ana I"] is None


@pytest.mark.parametrize(
    "params",
    [
        {"lemma": "šarru"},
        {"pos": "X"},
        {"source": "AHw"},
        {"period": "Kassite"},
        {"word": "a" * 201},
    ],
)
def test_invalid_parameters(params, client) -> None:
    result = client.simulate_get("/words/search", params=params)

    assert result.status == falcon.HTTP_UNPROCESSABLE_ENTITY


@pytest.mark.parametrize(
    "params", [{"limit": 0}, {"limit": MAX_PAGE_SIZE + 1}, {"offset": -1}]
)
def test_invalid_page(params, client) -> None:
    result = client.simulate_get("/words/search", params=params)

    assert result.status == falcon.HTTP_BAD_REQUEST


def test_nominal_patterns(client, words) -> None:
    result = client.simulate_get("/words/nominal-patterns")

    assert result.json == {
        "patterns": [{"value": "pars", "count": 1}, {"value": "parās", "count": 1}],
        "endings": [{"value": "ūt", "count": 1}],
    }
