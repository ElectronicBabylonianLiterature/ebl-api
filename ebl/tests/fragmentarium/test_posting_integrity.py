from copy import deepcopy
from random import Random

import pytest
from pymongo.errors import WriteError

from ebl.fragmentarium.infrastructure.canonical_signs import (
    CODES,
    FIELD,
    INDEX,
    QUERY_COLLATION,
    VERSION,
    candidate_stages,
    has_write_guard,
    stored_with_signs,
    write_validator,
)
from ebl.io.fragments.canonical_index import backfill, set_guard


def test_guard_type_checks_cover_version_and_ready_marker(database):
    source = database.create_collection("fragments")
    set_guard(source, False)
    record = stored_with_signs({"signs": "A"})
    record[FIELD]["version"] = float(VERSION)
    with pytest.raises(WriteError):
        source.insert_one(record)
    validator = write_validator(True)
    validator["$expr"]["$and"][1]["$literal"] = 1
    assert not has_write_guard({"validator": validator}, ready=True)


@pytest.mark.parametrize("offset", [False, True, 0.0, 1.0])
def test_preexisting_non_integer_offsets_cannot_publish(database, offset):
    source = database.fragments
    record = stored_with_signs({"signs": "A\nA"})
    record[FIELD]["lineNumbers"][0][int(offset)] = offset
    source.insert_one(record)
    source.create_index(CODES, name=INDEX, collation=QUERY_COLLATION)
    set_guard(source, False)
    assert list(backfill(source))[-1]["needsBackfill"] == 1
    with pytest.raises(ValueError, match="Incomplete coverage"):
        set_guard(source, True)
    assert not candidate_stages(source, ["A"])
    assert list(backfill(source, apply=True))[-1]["published"] == 1
    set_guard(source, True)
    assert candidate_stages(source, ["A"])
    assert all(type(i) is int for i in source.find_one()[FIELD]["lineNumbers"][0])


@pytest.mark.parametrize(
    "codes,rows",
    [
        (["A", "B"], [[0, 0], [1]]),
        (["A", "B"], [[1, 0], [1]]),
        (["A", "B"], [[0], [0, 1]]),
        (["A", "B"], [[0, 1], [2]]),
        (["A", "B"], [[0, 1], [-1]]),
        (["A", "B"], [[0, 1], [True]]),
        (["A", "B"], [[0, 1], [1.0]]),
        (["A", "B"], [[0, 1]]),
        (["A", "B"], [[0, 1], [1], []]),
        (["A", "A"], [[0, 1], [1]]),
        (["A", "B", "C"], [[0, 1], [1], []]),
        (["A", "B", ""], [[0], [1], [0]]),
        (["A"], [[0, 1]]),
        ([], []),
    ],
)
def test_guard_rejects_noncanonical_postings(database, codes, rows):
    source = database.create_collection("fragments")
    set_guard(source, False)
    record = stored_with_signs({"signs": "A  A\nA/B"})
    record[FIELD].update(codes=codes, lineNumbers=rows)
    with pytest.raises(WriteError) as error:
        source.insert_one(record)
    assert error.value.code == 121


def test_validator_agrees_with_writer_for_repeated_slash_and_compound_tokens(database):
    source = database.create_collection("fragments")
    set_guard(source, False)
    rng = Random(871)
    tokens = ["A", "A/B", "A/A", "C|B", "A|", "/", "B//C", "", "ABZ1", "ABZ01"]
    for _ in range(50):
        lines = [
            " ".join(rng.choices(tokens, k=rng.randint(0, 8)))
            for _ in range(rng.randint(1, 12))
        ]
        record = stored_with_signs({"signs": "\n".join(lines)})
        source.insert_one(deepcopy(record))
        if record[FIELD]["codes"]:
            record[FIELD]["lineNumbers"][0].pop()
            with pytest.raises(WriteError):
                source.insert_one(record)
