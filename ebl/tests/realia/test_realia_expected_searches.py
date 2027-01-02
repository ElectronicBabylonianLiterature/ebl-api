from typing import Mapping, Sequence

import pytest

from ebl.realia.infrastructure.mongo_realia_repository import MongoRealiaRepository
from ebl.tests.realia.realia_repository_helpers import insert_stored

ENTRIES: Mapping[str, Sequence[str]] = {
    "Assyrien (Geschichte)": ["Assyria (History)"],
    "Aštar": [],
    "Auge": ["Augen", "Eye"],
    "Balawat": [],
    "Basalt": [],
    "Beer, E. F. F.": [],
    "Beerdigung": ["Burial"],
    "Biene": ["Bee"],
    "Bier und Bierbereitung in Babylonien": ["Beer and brewery in Babylonia", "Beer"],
    "Bär": ["Bear"],
    "Çatal Hüyük": [],
    "Champollion, J.-F.": [],
    "Deucalion und Pyrrah": [],
    "Driver, G. R.": [],
    "Earali": [],
    "Eisen": ["Iron"],
    "Endogamie": ["Endogamy"],
    "Esel": ["Ass"],
    "Fisch": ["Fische", "Fish", "Aal", "Eel"],
    "Fish, T.": [],
    "Flussgottheiten": ["River gods"],
    "Gold": ["Gold A. In Sumerian and Akkadian sources"],
    "Goldschmied": ["Goldsmith"],
    "Hände": ["Hand"],
    "Handel": ["Trade"],
    "Hund": ["Hunde", "Dog A. Philological", "Dog B. In visual art"],
    "Idalion": [],
    "Inanna/Ištar": [],
    "Indogermanen": ["Indo-Europeans"],
    "Ironie": ["Irony"],
    "ius talionis": [],
    "Katze": ["Katzen", "Cat"],
    "Krieg, Kriegsgefangene": ["War", "prisoners of war"],
    "Lawazantiya": [],
    "Löwe": ["Löwen", "Löwe B. Archäologisch", "Lion A. I. In Mesopotamia"],
    "Löwenmensch": ["Lion-man"],
    "Metallbearbeitung": ["Metalworking"],
    "Ohr, Ohrenkrankheiten": ["Ear", "ear diseases and ailments", "Ohr"],
    "Recht": ["Recht A. In Mesopotamien", "Law"],
    "Salz, Versalzung": ["Salt", "salinization B. Archaeological"],
    "Sonne, Sonnenfinsternis": ["Sun", "solar eclipse"],
    "Starr, R. F.": [],
    "Stern, Sternkunde": ["Star", "astronomy"],
    "Sünde": ["Sin"],
    "Talion": [],
    "Ur": ["Ur A. I. Philological. In the 3rd millennium B.C."],
    "Ur (Theonym)": ["Ur"],
    "Uruk": [],
    "Warad-Sîn": [],
}

PROPOSED_FIRST_RESULTS: Sequence[Sequence[str]] = [
    ("lion", "Löwe"),
    ("sun", "Sonne, Sonnenfinsternis"),
    ("star", "Stern, Sternkunde"),
    ("ass", "Esel"),
    ("war", "Krieg, Kriegsgefangene"),
    ("law", "Recht"),
    ("ear", "Ohr, Ohrenkrankheiten"),
    ("bear", "Bär"),
    ("cat", "Katze"),
    ("bee", "Biene"),
    ("beer", "Bier und Bierbereitung in Babylonien"),
    ("salt", "Salz, Versalzung"),
    ("iron", "Eisen"),
    ("dog", "Hund"),
    ("fish", "Fisch"),
    ("river", "Flussgottheiten"),
    ("hand", "Hände"),
    ("eye", "Auge"),
    ("gold", "Gold"),
    ("Löwe", "Löwe"),
    ("Ur", "Ur"),
]


@pytest.fixture
def entries(realia_repository: MongoRealiaRepository) -> None:
    for identifier, related_terms in ENTRIES.items():
        insert_stored(
            realia_repository, {"_id": identifier, "relatedTerms": [*related_terms]}
        )


@pytest.mark.parametrize("query,expected", PROPOSED_FIRST_RESULTS)
def test_proposed_first_result(
    entries, realia_repository: MongoRealiaRepository, query: str, expected: str
) -> None:
    assert realia_repository.search(query)[0].id == expected


def test_proposed_order_for_lion(
    entries, realia_repository: MongoRealiaRepository
) -> None:
    assert [entry.id for entry in realia_repository.search("Lion")] == [
        "Löwe",
        "Löwenmensch",
        "Champollion, J.-F.",
        "Deucalion und Pyrrah",
        "Idalion",
        "ius talionis",
        "Talion",
    ]
