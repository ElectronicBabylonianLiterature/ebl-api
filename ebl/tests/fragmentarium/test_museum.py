import pytest

from ebl.fragmentarium.domain.museum import Museum


@pytest.mark.parametrize(
    "key,museum_name,city,country,url",
    [
        (
            "BIRMINGHAM_MUSEUM_AND_ART_GALLERY",
            "Birmingham Museum and Art Gallery",
            "Birmingham",
            "GB",
            "https://www.birminghammuseums.org.uk/",
        ),
        (
            "INSTITUTE_OF_ORIENTAL_MANUSCRIPTS",
            "Institute of Oriental Manuscripts of the Russian Academy of Sciences",
            "Saint Petersburg",
            "RU",
            "https://www.orientalstudies.ru/",
        ),
        (
            "NATIONAL_MUSEUM_OF_ALEPPO",
            "National Museum of Aleppo",
            "Aleppo",
            "SY",
            "https://dgam.gov.sy/?page_id=10483&lang=en",
        ),
        (
            "NATIONAL_MUSEUM_OF_DAMASCUS",
            "National Museum of Damascus",
            "Damascus",
            "SY",
            "https://dgam.gov.sy/?page_id=10483&lang=en",
        ),
        (
            "WORLD_MUSEUM_LIVERPOOL",
            "World Museum",
            "Liverpool",
            "GB",
            "https://www.liverpoolmuseums.org.uk/world-museum",
        ),
    ],
)
def test_museum_entry(key, museum_name, city, country, url) -> None:
    museum = Museum[key]

    assert museum.name == key
    assert museum.museum_name == museum_name
    assert museum.city == city
    assert museum.country == country
    assert museum.url == url
