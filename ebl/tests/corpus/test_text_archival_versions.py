from ebl.corpus.application.schemas import TextSchema
from ebl.corpus.domain.text import ArchivalVersion
from ebl.tests.factories.corpus import TextFactory

VERSION = ArchivalVersion(
    2, "2027-03-01", "https://example.org/enuma-elish-v2.pdf", "10.5282/ebl/l/1/2/v2"
)


def test_dump_archival_versions() -> None:
    text = TextFactory.build(archival_versions=(VERSION,))

    assert TextSchema().dump(text)["archivalVersions"] == [
        {
            "version": 2,
            "date": "2027-03-01",
            "url": "https://example.org/enuma-elish-v2.pdf",
            "doi": "10.5282/ebl/l/1/2/v2",
        }
    ]


def test_load_archival_versions() -> None:
    text = TextFactory.build(archival_versions=(VERSION,))

    assert TextSchema().load(TextSchema().dump(text)).archival_versions == (VERSION,)


def test_archival_versions_are_optional() -> None:
    data = TextSchema().dump(TextFactory.build())
    del data["archivalVersions"]

    assert TextSchema().load(data).archival_versions == ()


def test_doi_is_optional() -> None:
    data = TextSchema().dump(TextFactory.build())
    data["archivalVersions"] = [
        {"version": 1, "date": "2026-12-15", "url": "https://example.org/v1.pdf"}
    ]

    assert TextSchema().load(data).archival_versions == (
        ArchivalVersion(1, "2026-12-15", "https://example.org/v1.pdf"),
    )
