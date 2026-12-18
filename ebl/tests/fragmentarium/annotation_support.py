from hashlib import sha256
from io import BytesIO
from typing import Protocol, cast

import attr
from falcon import testing
from PIL import Image
from pymongo.collection import Collection

from ebl.app import create_app
from ebl.fragmentarium.application.annotation_validation import revision_of
from ebl.fragmentarium.application.annotation_target import AnnotationTarget
from ebl.media.application.media_stored import (
    DisplayRepresentationWriteRequest,
    OriginalRepresentationWriteRequest,
    StoredMedia,
    StoredMediaRepresentations,
)
from ebl.media.application.media_tiles import revision_for
from ebl.media.domain import (
    MediaChecksum,
    MediaRepresentation,
    MediaRepresentations,
    MediaImportSource,
)
from ebl.media.infrastructure.mongo_media_repository import MongoMediaRepository
from ebl.media.web.bootstrap import create_media_runtime
from ebl.tests.factories.fragment import FragmentFactory
from ebl.tests.media.factories import association, photo_media, DEFAULT_MEDIA_ID
from ebl.transliteration.domain.atf_parsers.lark_parser import parse_atf_lark
from ebl.transliteration.domain.museum_number import MuseumNumber


def ku_lines(count: int) -> str:
    return "\n".join(f"{line + 1}. ku" for line in range(count))


def box(identifier: str = "one", x: int = 10, *, line: int = 0) -> dict:
    return {
        "geometry": {"x": x, "y": 20, "width": 10, "height": 20},
        "data": {
            "id": identifier,
            "value": "ku",
            "type": "HasSign",
            "signName": "KU",
            "path": [line, 0, 0],
        },
    }


def seed(
    repository,
    runtime,
    number,
    identifier=DEFAULT_MEDIA_ID,
    color="red",
    *,
    jpeg: bytes | None = None,
):
    if jpeg is None:
        with BytesIO() as buffer, Image.new("RGB", (100, 120), color) as image:
            image.save(buffer, "PNG")
            content = buffer.getvalue()
    else:
        content = jpeg
    rep = MediaRepresentation(
        "image/jpeg" if jpeg is not None else "image/png",
        100,
        120,
        len(content),
        MediaChecksum(value=sha256(content).hexdigest()),
    )
    media = photo_media(
        media_id_=identifier,
        associations=(association(fragment_id=number, is_primary=False),),
        media_representations=MediaRepresentations(rep, display=rep),
        import_source=MediaImportSource(
            "gridfs", f"str:{identifier}", container="photos"
        ),
    )
    original = runtime.store.write_original(
        OriginalRepresentationWriteRequest(media.id, BytesIO(content), rep)
    )
    display = runtime.store.write_display(
        DisplayRepresentationWriteRequest(media.id, BytesIO(content), rep)
    )
    stored = StoredMedia(media, StoredMediaRepresentations(original, display=display))
    repository.create(stored)
    return AnnotationTarget(number, media.id, revision_for(media))


class AnnotationResponse(Protocol):
    status_code: int
    headers: dict
    json: dict


class Editor:
    def __init__(
        self, database, context, number="K.1", *, atf: str = "1. ku-nu"
    ) -> None:
        self.database = database
        database["signs"].update_one(
            {"_id": "KU"},
            {"$setOnInsert": {"lists": [], "values": [{"value": "ku", "subIndex": 1}]}},
            upsert=True,
        )
        self.repository = MongoMediaRepository(database)
        self.repository.create_indexes()
        self.runtime = create_media_runtime(database)
        self.context = attr.evolve(context, media=self.runtime)
        self.number = MuseumNumber.of(number)
        self.fragment = FragmentFactory.build(
            number=self.number, references=(), text=parse_atf_lark(atf)
        )
        self.context.fragment_repository.create(self.fragment)
        self.text_revision = revision_of(self.fragment.text)
        self.target = seed(self.repository, self.runtime, self.number)
        self.url = f"/fragments/{number}/annotations"
        self.client = testing.TestClient(create_app(self.context))
        self.service = self.context.get_annotations_service()

    def get(self, target=None, generate=False) -> AnnotationResponse:
        target = target or self.target
        result = self.client.simulate_get(
            self.url,
            params={
                "mediaId": str(target.media_id),
                "revision": target.revision,
                "generateAnnotations": "true" if generate else "false",
            },
        )

        assert isinstance(result, testing.Result)
        return cast(AnnotationResponse, result)

    def sign_images(self, name: str) -> list[dict]:
        result = self.client.simulate_get(f"/signs/{name}/images")
        assert isinstance(result, testing.Result)
        assert result.status_code == 200
        images = result.json
        assert isinstance(images, list)
        return images

    def post(self, entries, version=0, target=None, **extra) -> AnnotationResponse:
        target = target or self.target
        result = self.client.simulate_post(
            self.url,
            json={
                **target.key,
                "revision": target.revision,
                "annotationRevision": version,
                "annotations": entries,
                "textRevision": self.text_revision,
                **extra,
            },
        )

        assert isinstance(result, testing.Result)
        return cast(AnnotationResponse, result)

    def state(self):
        return [
            list(self.database[name].find())
            for name in (
                "annotations",
                "cropped_sign_images",
                "changelog",
                "media",
                "fragments",
            )
        ]


def disable_legacy(context, monkeypatch):
    monkeypatch.setenv("LEGACY_PHOTOS_ENABLED", "false")

    def deny(*args, **kwargs):
        raise AssertionError("Legacy photo access")

    find = Collection.find

    def guarded(collection, *args, **kwargs):
        if collection.name.startswith(("photos.", "thumbnails.")):
            deny()
        return find(collection, *args, **kwargs)

    aggregate = Collection.aggregate

    def guarded_pipeline(collection, pipeline, *args, **kwargs):
        if "photos.files" in str(pipeline) or "thumbnails.files" in str(pipeline):
            deny()
        return aggregate(collection, pipeline, *args, **kwargs)

    monkeypatch.setattr(Collection, "aggregate", guarded_pipeline)
    monkeypatch.setattr(Collection, "find", guarded)
    for method in ("query_by_file_name", "query_if_file_exists"):
        monkeypatch.setattr(context.photo_repository, method, deny)


def insert_bound(database, records):
    database["annotations"].insert_many(
        [
            {
                **row,
                "mediaId": DEFAULT_MEDIA_ID,
                "revision": "a" * 64,
                "annotationRevision": 1,
                "frame": "upright-percent-v1",
            }
            for row in records
        ]
    )
