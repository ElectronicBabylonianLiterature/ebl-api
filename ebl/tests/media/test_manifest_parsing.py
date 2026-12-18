import pytest

from ebl.common.domain.scopes import Scope
from ebl.media.domain import MediaType
from ebl.media.infrastructure.manifest_parsing import (
    ManifestError,
    media_id_for,
    parse_manifest,
)
from ebl.tests.media.manifest_import_helpers import SYSTEM, item
from ebl.transliteration.domain.museum_number import MuseumNumber


def test_parse_manifest() -> None:
    manifest = parse_manifest({"system": SYSTEM, "items": [item()]})
    parsed = manifest.items[0]
    assert manifest.system == SYSTEM
    assert parsed.media_type is MediaType.COPY
    assert parsed.fragments == [MuseumNumber.of("Msk.7222")]
    assert parsed.authorized_scopes == [Scope.READ_ARNAUD_MEDIA]


@pytest.mark.parametrize(
    "document",
    [
        {"items": [item()]},
        {"system": SYSTEM, "items": []},
        {"system": SYSTEM, "items": [item(), item()]},
        {"system": SYSTEM, "items": [item(fragments=("Msk.7222", "Msk.7222"))]},
        {"system": SYSTEM, "items": [item(authorizedScopes=["read:NOPE-media"])]},
        {"system": SYSTEM, "items": [item(authorizedScopes="read:ARNAUD-media")]},
        {"system": SYSTEM, "items": [{"fileId": "x", "fragments": ["Msk.1"]}]},
        {"system": SYSTEM, "items": [item(fragments=())]},
        {"system": SYSTEM, "items": [item(fileId="")]},
        {"system": SYSTEM, "items": [item(authorizedScopes=[])]},
        {"system": SYSTEM, "items": ["not an object"]},
        {"system": SYSTEM, "items": [item(references=[{"pages": "23"}])]},
        {"system": SYSTEM, "items": [item(references=[{"id": "x", "pages": ""}])]},
        {"system": SYSTEM, "items": [item(references=[42])]},
        {"system": SYSTEM, "items": [item(references="arnaud1985textes")]},
        {"system": SYSTEM, "items": [item(references=["arnaud1985textes"])]},
        {"system": SYSTEM, "items": [item(authorizedScopes=["read:ARNAUD"])]},
        {"system": SYSTEM, "items": [item(fileId="p23\nMsk.7222")]},
        {"system": "a\nb", "items": [item()]},
        {"system": SYSTEM, "items": [item(type="DRAWING")]},
        ["not", "an", "object"],
    ],
)
def test_parse_manifest_rejects_invalid_documents(document: object) -> None:
    with pytest.raises(ManifestError):
        parse_manifest(document)


def test_unrestricted_items_need_explicit_permission() -> None:
    document = {"system": SYSTEM, "items": [item(authorizedScopes=[])]}
    manifest = parse_manifest(document, allow_unrestricted=True)
    assert manifest.items[0].authorized_scopes == []


def test_media_ids_are_deterministic() -> None:
    assert media_id_for(SYSTEM, "p23/Msk.7222") == media_id_for(SYSTEM, "p23/Msk.7222")
    assert media_id_for(SYSTEM, "p23/Msk.7222") != media_id_for(SYSTEM, "p24/Msk.7222")
