from collections import Counter
from typing import Any

import pytest
from pymongo.collection import Collection
from pymongo.database import Database

from ebl.context import Context
from ebl.tests.fragmentarium.annotation_support import Editor, seed
from ebl.tests.media.web.helpers import body, get


@pytest.mark.parametrize("count", [1, 10])
def test_gallery_batches_storage_reads(
    database: Database, context: Context, monkeypatch: pytest.MonkeyPatch, count: int
) -> None:
    editor = Editor(database, context)
    for index in range(1, count):
        seed(
            editor.repository,
            editor.runtime,
            editor.number,
            f"550e8400-e29b-41d4-a716-44665544000{index}",
        )
    calls: Counter[str] = Counter()
    find = Collection.find

    def track(collection: Collection, *args: Any, **kwargs: Any) -> Any:
        calls[collection.name] += 1
        return find(collection, *args, **kwargs)

    monkeypatch.setattr(Collection, "find", track)
    photos = body(get(editor.client, "/media?fragment=K.1"))["media"]
    assert len(photos) == count
    assert all(
        photo["representations"]["original"]["annotationReady"] for photo in photos
    )
    for name in ("media", "mediaFiles", "media.files"):
        assert calls[name] == 1


def test_bad_file_metadata_only_disables_the_affected_photo(
    database: Database, context: Context
) -> None:
    editor = Editor(database, context)
    database["media.files"].update_many({}, {"$set": {"metadata": None}})
    seed(
        editor.repository,
        editor.runtime,
        editor.number,
        "550e8400-e29b-41d4-a716-446655440002",
    )
    photos = body(get(editor.client, "/media?fragment=K.1"))["media"]
    assert sorted(
        photo["representations"]["original"]["annotationReady"] for photo in photos
    ) == [False, True]
