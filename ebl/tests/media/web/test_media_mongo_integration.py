from falcon import testing
from pymongo.database import Database

from ebl.app import create_app
from ebl.context import Context
from ebl.tests.factories.fragment import FragmentFactory
from ebl.transliteration.domain.museum_number import MuseumNumber
from ebl.media.web.fragment_media_enricher import FragmentMediaEnricher
from ebl.tests.media.web.helpers import body, get
from ebl.tests.media.web.mongo_test_support import (
    MediaReadCounter,
    context_with_media,
    monitored_client,
    png_bytes,
    seed_runtime,
)
from ebl.media.web.bootstrap import create_media_runtime
from ebl.media.domain import MediaRepresentation, MediaRepresentations
from ebl.media.infrastructure.media_documents import stored_document
from ebl.media.infrastructure.mongo_media_tiles import cache_key
from ebl.media.infrastructure.tile_thumbnail import small_thumbnail
from ebl.tests.media.factories import association, checksum, photo_media, stored_media
from ebl.tests.media.infrastructure.persistence_helpers import image_bytes


def test_mongo_gridfs_media_round_trip(database: Database, context: Context) -> None:
    runtime, stored = seed_runtime(database, context)
    client = testing.TestClient(create_app(context_with_media(context, runtime)))
    listing = get(client, "/media?fragment=A%2FB.1")
    assert listing.status_code == 200
    [media] = body(listing)["media"]
    assert media["id"] == str(stored.media.id)
    assert media["isPrimary"] is False
    assert media["representations"]["thumbnails"] == {}
    binary = get(client, media["representations"]["original"]["url"])
    assert binary.status_code == 200
    assert binary.content == png_bytes()
    assert (
        get(client, f"/media/{stored.media.id}/display?fragment=A%2FB.1").status_code
        == 404
    )


def test_real_mongo_summary_uses_one_batch_read(
    database: Database, context: Context
) -> None:
    seed_runtime(database, context)
    counter = MediaReadCounter()
    with monitored_client(database, counter) as client:
        runtime = create_media_runtime(client[database.name])
        rows: list[dict] = [
            {"museumNumber": {"prefix": "A/B", "number": "1", "suffix": ""}},
            {
                "museumNumber": {"prefix": "K", "number": "99", "suffix": ""},
                "hasPhoto": True,
            },
        ]
        enriched = FragmentMediaEnricher(runtime.service).enrich_rows(rows)
    assert counter.count == 1
    assert enriched[0]["mediaSummary"] == {"count": 1, "types": ["PHOTO"]}
    assert enriched[1]["mediaSummary"] == {"count": 0, "types": []}
    assert enriched[1]["hasPhoto"] is False


def test_api_construction_does_not_create_media_indexes(database: Database) -> None:
    create_media_runtime(database)
    assert database.list_collection_names() == []


def test_deferred_preview_uses_authorized_small_thumbnail(
    database: Database, context: Context
) -> None:
    context.fragment_repository.create(
        FragmentFactory.build(number=MuseumNumber.of("K.1"), references=())
    )
    original = MediaRepresentation("image/jpeg", 8001, 5000, 4000, checksum())
    photo = photo_media(
        media_representations=MediaRepresentations(original),
        associations=(association(is_primary=False),),
    )
    database["media"].insert_one(stored_document(stored_media(photo)))
    key = cache_key(photo)
    assert key
    small = small_thumbnail(key, "g", image_bytes("JPEG"))
    database["mediaTiles"].insert_one(
        {"_id": key, "generation": "g", "info": {}, "small": small}
    )
    client = testing.TestClient(
        create_app(context_with_media(context, create_media_runtime(database)))
    )
    [row] = body(get(client, "/fragments/query?number=K.1&limit=1"))["items"]
    summary = row["mediaSummary"]
    assert summary["thumbnailMediaId"] == str(photo.id)
    assert "primary" not in summary
    path = summary["thumbnail"]["url"]
    response = get(client, path)
    assert response.status_code == 200 and response.content == small["image"]
    assert get(client, path.replace("small", "medium")).status_code == 404
    database["mediaTiles"].update_one({"_id": key}, {"$set": {"generation": "another"}})
    assert get(client, path).status_code == 404
    [updated] = body(get(client, "/fragments/query?number=K.1&limit=1"))["items"]
    assert updated["mediaSummary"] == {"count": 1, "types": ["PHOTO"]}
