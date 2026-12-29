import pytest

from ebl.common.query.position_index import PositionIndex
from ebl.common.query.sign_positions import matching_starts
from ebl.transliteration.domain.transliteration_query import Step


def fragment_index(*keys: str, signs: str = "A") -> PositionIndex:
    index = PositionIndex()
    for position, key in enumerate(keys):
        index.keys.append(key)
        index.order[key] = (position,)
        index.add_stream(position, signs, [0])
        index.documents.append({"_id": key})
    return index


def matching_keys(index: PositionIndex) -> set[str]:
    matches = index.matching_documents(((Step("sign", "A"),),))
    return {document["_id"] for _, _, document, _ in matches}


def test_last_allowed_sign_is_indexed_but_one_more_rejects_the_line() -> None:
    signs = "A " * 4095 + "B"
    index = fragment_index("K.1", signs=signs)
    assert index.starts(((Step("sign", "B"),),)) == {0: [0]}

    with pytest.raises(ValueError, match="Oversized sign line"):
        fragment_index("K.1", signs=signs + " A")


def test_empty_pattern_has_no_starts_even_with_candidate_rows() -> None:
    starts = matching_starts((), "$signs", candidate_rows={"$literal": [0]})
    assert starts == {"$literal": []}


def test_patch_cannot_replace_a_document_outside_the_change_set() -> None:
    index = fragment_index("K.1", "K.2")
    patch = fragment_index("K.2", signs="B")

    assert index.updated(patch, {"K.1"}) is None
    assert matching_keys(index) == {"K.1", "K.2"}


def test_reordering_must_replace_deleted_keys_with_inserted_keys() -> None:
    index = fragment_index("K.1", "K.2")
    patch = fragment_index("K.3")
    changed = {"K.2", "K.3"}

    stale: dict[object, tuple] = {"K.2": (0,), "K.3": (1,)}
    assert index.updated(patch, changed, order=stale) is None
    updated = index.updated(patch, changed, order={"K.1": (0,), "K.3": (1,)})
    assert updated is not None
    assert updated.order == {"K.1": (0,), "K.3": (1,)}
    assert matching_keys(updated) == {"K.1", "K.3"}
    assert matching_keys(index) == {"K.1", "K.2"}


def test_insert_without_an_order_entry_cannot_be_published() -> None:
    index = fragment_index("K.1")
    patch = fragment_index("K.2")
    patch.order.clear()

    assert index.updated(patch, {"K.2"}) is None
    assert matching_keys(index) == {"K.1"}


def test_seventeenth_deletion_exceeds_the_small_index_change_limit() -> None:
    keys = [f"K.{number}" for number in range(1, 18)]
    index = fragment_index(*keys)
    remaining = index.updated(PositionIndex(), set(keys[:16]))
    assert remaining is not None

    assert remaining.updated(PositionIndex(), {"K.17"}) is None
    assert matching_keys(remaining) == {"K.17"}
    assert matching_keys(index) == set(keys)


def test_partial_replacement_still_counts_the_entire_retained_patch() -> None:
    keys = [f"K.{number}" for number in range(1, 17)]
    index = PositionIndex().updated(fragment_index(*keys), set(keys))
    assert index is not None

    assert index.updated(fragment_index("K.1", signs="B"), {"K.1"}) is None
    assert matching_keys(index) == set(keys)
