from unittest.mock import Mock

import pytest
from pymongo.collection import Collection
from pymongo.database import Database

from ebl.fragmentarium.infrastructure.fragment_position_index import (
    build_fragment_index,
    fragment_page,
)
from ebl.transliteration.domain.transliteration_query import literal_line


def test_empty_sign_stream_does_not_shift_fragment_matches(database: Database) -> None:
    database.fragments.insert_many(
        [
            {"_id": "K.1", "_sortKey": 1, "signs": ""},
            {
                "_id": "K.2",
                "_sortKey": 2,
                "signs": "KU",
                "text": {"lines": [{"type": "Surface"}, {"type": "TextLine"}]},
            },
        ]
    )

    index = build_fragment_index(database.fragments)
    page = fragment_page(index, (literal_line("KU"),), {"limit": 1})

    assert index.keys == ["K.2"]
    assert page["totalDocuments"] == page["matchCountTotal"] == 1
    assert page["items"][0]["_id"] == "K.2"
    assert page["items"][0]["matchingLines"] == [1]


@pytest.mark.parametrize("sort_key", ["12a", "1234567890123456789"])
def test_unsupported_fragment_sort_key_rejects_snapshot(
    database: Database, sort_key: str
) -> None:
    database.fragments.insert_one(
        {
            "_id": "K.1",
            "_sortKey": sort_key,
            "signs": "KU",
            "text": {"lines": [{"type": "TextLine"}]},
        }
    )

    with pytest.raises(ValueError, match="Unsupported fragment sort key"):
        build_fragment_index(database.fragments)


def test_only_full_snapshot_requires_sorted_aggregation_results() -> None:
    source = Mock(spec=Collection)
    source.aggregate.return_value = [
        {
            "_id": f"K.{rank}",
            "identity": {f"K.{rank}": f"K.{rank}"},
            "_sortKey": rank,
            "signs": "KU",
            "types": ["TextLine"],
        }
        for rank in (10, 2)
    ]

    with pytest.raises(ValueError, match="Fragment order disagrees with MongoDB"):
        build_fragment_index(source)

    patch = build_fragment_index(source, keys=["K.10", "K.2"])
    page = fragment_page(patch, (literal_line("KU"),), {"limit": 2})
    assert [item["_id"] for item in page["items"]] == ["K.2", "K.10"]
