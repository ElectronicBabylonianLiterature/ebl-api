import pytest

from ebl.common.domain.period import Period
from ebl.fragmentarium.domain.folios import Folio, Folios
from ebl.fragmentarium.domain.fragment import (
    Acquisition,
    Fragment,
    Genre,
    Measure,
    Notes,
    Script,
    UncuratedReference,
)
from ebl.fragmentarium.domain.joins import Joins
from ebl.tests.factories.bibliography import ReferenceFactory
from ebl.tests.factories.fragment import FragmentFactory
from ebl.tests.factories.record import RecordFactory
from ebl.transliteration.domain.markup import EmphasisPart, StringPart
from ebl.transliteration.domain.museum_number import MuseumNumber
from ebl.transliteration.domain.text import Text


def test_number() -> None:
    number = MuseumNumber("K", "1")
    fragment = FragmentFactory.build(number=number)
    assert fragment.number == number


def test_accession() -> None:
    fragment = FragmentFactory.build(accession="accession-3")
    assert fragment.accession == "accession-3"


def test_cdli_images() -> None:
    fragment = FragmentFactory.build(
        cdli_images=["dl/photo/P550449.jpg", "dl/lineart/P550449_l.jpg"]
    )
    assert fragment.cdli_images == [
        "dl/photo/P550449.jpg",
        "dl/lineart/P550449_l.jpg",
    ]


def test_traditional_references() -> None:
    fragment = FragmentFactory.build(
        traditional_references=["CT 1, 12", "CT I, 12", "CT I 12"]
    )
    assert fragment.traditional_references == ["CT 1, 12", "CT I, 12", "CT I 12"]


def test_publication() -> None:
    fragment = FragmentFactory.build(publication="publication")
    assert fragment.publication == "publication"


def test_acquisition() -> None:
    acquisition = Acquisition(
        description="Clay tablet purchase", supplier="Antiquities Gallery", date=1925
    )
    fragment = FragmentFactory.build(acquisitions=(acquisition,))

    assert isinstance(fragment.acquisitions, tuple)
    assert isinstance(fragment.acquisitions[0], Acquisition)
    assert fragment.acquisitions[0].description == "Clay tablet purchase"
    assert fragment.acquisitions[0].supplier == "Antiquities Gallery"
    assert fragment.acquisitions[0].date == 1925

    fragment = FragmentFactory.build(acquisitions=())
    assert fragment.acquisitions == ()


def test_multiple_acquisitions() -> None:
    first = Acquisition(description="First purchase", supplier="Gallery A", date=1920)
    second = Acquisition(description="Second purchase", supplier="Gallery B", date=1930)

    fragment = FragmentFactory.build(acquisitions=(first, second))

    assert isinstance(fragment.acquisitions, tuple)
    assert fragment.acquisitions == (first, second)


def test_description() -> None:
    fragment = FragmentFactory.build(description="description")
    assert fragment.description == "description"


def test_collection() -> None:
    fragment = FragmentFactory.build(collection="Collection")
    assert fragment.collection == "Collection"


def test_script() -> None:
    script = Script(Period.PRESARGONIC)
    fragment = FragmentFactory.build(script=script)
    assert fragment.script == script


def test_museum() -> None:
    fragment = FragmentFactory.build(museum="Museum")
    assert fragment.museum == "Museum"


def test_length() -> None:
    fragment = FragmentFactory.build()
    assert fragment.length == Measure()


def test_width() -> None:
    fragment = FragmentFactory.build()
    assert fragment.width == Measure()


def test_thickness() -> None:
    fragment = FragmentFactory.build()
    assert fragment.thickness == Measure()


def test_joins() -> None:
    fragment = FragmentFactory.build()
    assert fragment.joins == Joins()


def test_notes() -> None:
    fragment = FragmentFactory.build()
    assert fragment.notes == Notes("notes", (StringPart("notes"),))


def test_set_notes() -> None:
    text = "Some @i{notes}"
    fragment = FragmentFactory.build()
    updated_fragment = fragment.set_notes(text)

    assert updated_fragment.notes == Notes(
        text, (StringPart("Some "), EmphasisPart("notes"))
    )


def test_record() -> None:
    record = RecordFactory.build()
    fragment = Fragment(MuseumNumber.of("X.1"), record=record)
    assert fragment.record == record


def test_folios() -> None:
    fragment = FragmentFactory.build()
    assert fragment.folios == Folios((Folio("WGL", "1"), Folio("ARG", "1")))


def test_text() -> None:
    fragment = FragmentFactory.build()
    assert fragment.text == Text()


def test_uncurated_references() -> None:
    uncurated_references = (
        UncuratedReference("7(0)"),
        UncuratedReference("CAD 51", (34, 56)),
        UncuratedReference("7(1)"),
    )
    fragment = FragmentFactory.build(uncurated_references=uncurated_references)
    assert fragment.uncurated_references == uncurated_references


def test_uncurated_references_none() -> None:
    fragment = FragmentFactory.build()
    assert fragment.uncurated_references is None


def test_references() -> None:
    reference = RecordFactory.build()
    fragment = FragmentFactory.build(references=(reference,))
    assert fragment.references == (reference,)


def test_references_default() -> None:
    fragment = FragmentFactory.build()
    assert fragment.references == ()


def test_set_references() -> None:
    fragment = FragmentFactory.build()
    references = (ReferenceFactory.build(),)
    updated_fragment = fragment.set_references(references)

    assert updated_fragment.references == references


def test_genre() -> None:
    genres = (Genre(["ARCHIVAL", "Administrative", "Lists"], False),)
    fragment = FragmentFactory.build(genres=genres)
    assert fragment.genres == genres


def test_set_genre() -> None:
    updated_genres = (Genre(["ARCHIVAL", "Administrative", "Lists"], True),)
    fragment = FragmentFactory.build(genres=())
    updated_fragment = fragment.set_genres(updated_genres)
    assert updated_fragment.genres == updated_genres


def test_invalid_genre() -> None:
    with pytest.raises(ValueError, match="is not a valid genre"):
        Genre(["xyz", "wrq"], False)


def test_scopes() -> None:
    scopes = ["CAIC"]
    fragment = FragmentFactory.build(authorized_scopes=scopes)
    assert fragment.authorized_scopes == scopes
