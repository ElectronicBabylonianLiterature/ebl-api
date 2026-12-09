# Library sign indexing on the representative development snapshot

The comparison uses backend PR 1 at `767f45105a3b` and the stacked indexing
implementation at `be6586fa1484`. Both ran via `task start` in the retained
backend Dev Container with one loopback client and four Waitress threads.
The indexed database `ebl_search_pr3_6004` is a fresh clone of the local
`ebl_fu_original_20261209` snapshot, including its original indexes.
Backfill published 329,099 documents with zero write conflicts. Reconciliation
finished before the first accelerated request. The additional index occupied
10,178,560 bytes according to `collStats.indexSizes`.

## Complete guest HTTP responses

One warm-up pair preceded 100 ordinary paired observations of the Library
`MUNSUB` search. Each pair varied execution order. On all 101 pairs the two
responses had equal raw-body SHA-256 digests and returned HTTP 200.

| Local API | Warm-up (ms) | Ordinary requests | Median (ms) | p95 (ms) |
| --- | ---: | ---: | ---: | ---: |
| PR 1 authoritative pipeline | 1,929.80 | 100 | 1,780.54 | 2,146.71 |
| PR 3 guarded pipeline | 152.25 | 100 | 152.44 | 244.11 |

These local measurements include capability checks, authoritative verification,
preview hydration and response transfer. Other development activity shared the
machine. The first pair used a warm database after preparation and startup.
There is no cold-storage or production latency estimate.

## Unhinted plans

MongoDB `explain` with `executionStats` ran separately from the ordinary
observations. Each query used the standard Library collation and full sign,
scope, location and pagination pipeline. Cursor rows count parents remaining
after the initial cursor predicates. They precede aggregation and previews.

| ABZ code | Fallback docs / keys | Indexed docs / keys | Cursor rows in both |
| --- | ---: | ---: | ---: |
| ABZ543 (rare) | 329,099 / 0 | 14 / 14 | 13 |
| ABZ539 (medium) | 329,099 / 0 | 1,424 / 1,424 | 1,416 |
| ABZ13 (common) | 329,099 / 0 | 28,246 / 28,246 | 28,117 |

All three accelerated plans chose `fragment_canonical_sign_en_numeric_shifted`
without a hint. Frequent-sign preview and matching work still scales with the
number of candidates. Unsupported grammar or absent readiness uses the complete
PR 1 pipeline. An allowlisted query on an unprepared database also pays for
a collection-options lookup. Data corruption and interrupted reconciliation
are covered by focused faults, without representative failure-mode timings.

## Write overhead

For the storage comparison, each arm received the same 100 persisted,
nonempty-sign transliteration update payloads. The order alternated by parent.
Each write changed the sign stream and set the serialized text and associated
fields present in that record on a separate local tmpfs MongoDB. Timings
include Python derivation, a round trip, index maintenance and strict database
validation for the indexed arm. They exclude API authorization and serialization.

| Storage write | Observations | Median (ms) | p95 (ms) |
| --- | ---: | ---: | ---: |
| Original fields | 100 | 0.541 | 1.355 |
| Maintained candidates | 100 | 0.801 | 2.141 |

## Regression checks

The standalone test run passed 85 affected cases. After adding empty-collection,
duplicate-publication, unrelated-validator and transaction-rollback coverage
and hardening re-reconciliation, the replica-set run passed 88 cases. It
used the same eight affected test modules. The rollback test binds the actual
repository collection update to a test transaction and verifies that abort
restores the full prior fragment. Ordinary application writes remain atomic
single-document operations without a transaction dependency.

```sh
python -m pytest -q --disable-warnings \
  ebl/tests/fragmentarium/test_canonical_sign_index.py \
  ebl/tests/io/test_fragment_writer.py \
  ebl/tests/io/test_fragment_importer_cli.py \
  ebl/tests/fragmentarium/test_fragment_repository_{crud,storage,updates,scope_compatibility,query}.py
```

With a dedicated disposable replica set for this command, set `CI=true`,
`MONGODB_URI` and `MONGODB_DB` explicitly. The pytest fixtures allocate temporary
databases. The full backend suite was outside the requested test scope.

## Review regression checks

An index with strength 1 enabled candidate filtering on the prior head
`6b5132aa`. Six live MongoDB index replacements now exercise the effective
collation check. Each test first uses a compiled MUNSUB query with a compatible
index and then replaces it with an incompatible index. Separate tests simulate
connectivity errors at both metadata operations and verify that the repository
makes no subsequent aggregation attempt.

```sh
poetry run pytest -q \
  ebl/tests/fragmentarium/test_canonical_sign_{index,routing,maintenance}.py \
  --cov=ebl.fragmentarium.infrastructure.canonical_signs \
  --cov=ebl.io.fragments.canonical_index --cov-report=term-missing
```

The disposable replica set passed all 22 tests with 100% statement coverage
in both application modules. Standalone MongoDB passed 21 with the transaction
rollback case excluded. A separate `task start` process served one synthetic
matching fragment through `/fragments/query?transliteration=MUNSUB&limit=2`.
The ready index and two requests after replacement with the incompatible
index returned HTTP 200 and equal complete JSON responses. The process logged
one index fallback warning for the two requests.
