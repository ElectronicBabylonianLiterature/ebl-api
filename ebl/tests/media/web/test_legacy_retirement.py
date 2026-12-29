from typing import Callable

import attr
import pytest
from falcon import testing
from pymongo.database import Database

from ebl.app import create_app
from ebl.common.domain.scopes import Scope
from ebl.context import Context
from ebl.media.application.media_stored import StoredMedia
from ebl.tests.factories.fragment import InterestingFragmentFactory
from ebl.transliteration.domain.museum_number import MuseumNumber
from ebl.tests.fragmentarium.annotation_support import disable_legacy
from ebl.tests.media.factories import association
from ebl.tests.media.in_memory_media import InMemoryMediaRepository
from ebl.tests.media.web.helpers import body, get


@pytest.mark.parametrize("delete", [False, True])
@pytest.mark.usefixtures("legacy_photo_routes")
def test_archived_restriction_outlives_active_association(
    media_client: testing.TestClient,
    media_repository: InMemoryMediaRepository,
    create_media: Callable[..., StoredMedia],
    delete: bool,
) -> None:
    stored = create_media()
    photo = attr.evolve(stored.media, authorized_scopes=(Scope.READ_ARNAUD_MEDIA,))
    media_repository.replace(attr.evolve(stored, media=photo))
    if delete:
        removed = media_repository.delete(photo.id)
        assert removed
        media_repository.finish_delete(removed)
    else:
        shifted = attr.evolve(photo, associations=(association(fragment_id="K.2"),))
        media_repository.replace(attr.evolve(stored, media=shifted))
    for suffix in ("photo", "thumbnail/small"):
        assert get(media_client, f"/fragments/K.1/{suffix}").status_code == 404
    assert not body(get(media_client, "/fragments/K.1"))["hasPhoto"]
    [row] = body(get(media_client, "/fragments/query?number=K.1&limit=1"))["items"]
    assert not row["hasPhoto"]
    assert "thumbnailPath" not in row


def test_media_only_avoids_legacy_buckets(
    media_context: Context,
    create_media: Callable[..., StoredMedia],
    database: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    create_media(svg=True)
    database["fragments"].update_one(
        {"_id": "K.1"}, {"$unset": {"authorizedScopes": ""}}
    )
    disable_legacy(media_context, monkeypatch)
    monkeypatch.delenv("LEGACY_PHOTOS_ENABLED", raising=False)
    client = testing.TestClient(create_app(media_context))
    for suffix in ("photo", "thumbnail/small"):
        assert get(client, f"/fragments/K.1/{suffix}").status_code == 404
    assert not body(get(client, "/fragments/K.1"))["hasPhoto"]
    [row] = body(get(client, "/fragments/query?number=K.1&limit=1"))["items"]
    assert not row["hasPhoto"]
    assert "thumbnailPath" not in row
    assert get(client, "/fragments/retrieve-all").status_code == 200
    assert get(client, "/fragments?interesting=true").status_code == 200


def test_media_only_interesting_fragments_require_public_photos(
    media_context: Context,
    database: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LEGACY_PHOTOS_ENABLED", "false")
    repository = media_context.fragment_repository
    number = MuseumNumber.of("K.201")
    repository.create(InterestingFragmentFactory.build(number=number))
    database["media"].insert_one(
        {
            "_id": "test-photo",
            "state": "active",
            "type": "PHOTO",
            "associations": [{"fragmentId": str(number)}],
            "authorizedScopes": ["read:ARNAUD-media"],
        }
    )
    assert repository.query_path_of_the_pioneers(()) == []
    database["media"].update_one(
        {"_id": "test-photo"}, {"$set": {"authorizedScopes": []}}
    )
    [found] = repository.query_path_of_the_pioneers(())
    assert found.number == number
