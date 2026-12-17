# Transliteration search

This release replaces sign matching for Library, Corpus, the chapter list and passage detail in one cutover. It preserves the HTTP fields, the ATF parser and sign standardization. The sign matcher uses positional matching in both the MongoDB and in-memory implementations. The old `EBL_CANONICAL_SIGN_READS` setting can be removed.

## Match rules

- A reading resolves through the sign list. A sign repeated on a single line counts once for a single-line search. Slash readings share one position, including when a second sign follows. The match for `kur ma` can therefore start at `kur/ma ma`.
- Search for a single reading or use a bracket choice. For example, `a e₂ mah ur`, `a kid mah ur` and `a [e₂|kid] mah ur` all match stored `a E₂/KID mah ur`. The literal query `a e₂/kid mah ur` has no match. A slash inside a compound grapheme retains its ATF meaning.
- `?` consumes one position and `*` consumes one or more positions. Both stay on their line. `[a|b c]` chooses between sequences of different lengths. Empty branches and nested choices are invalid.
- Recognized compound graphemes keep internal ATF flags. In `[ma |U.BA| ta]` the restored signs form a sequence. For compatibility, `[ma |ti| ta]` with a plain reading between two nonempty branches remains a three-way choice. Supply one transliteration parameter per request.
- Multiple query lines must match consecutive sign lines in one stream. Summary counts include overlapping starts. Detail views display non-overlapping passages. Corpus deduplicates matching line and variant pairs across manuscripts.
- `/corpus/query` reports complete windows of literary lines and variants. `/textsearch` can also display colophons. Neither counts a match that needs an unplaced line, which has no result field. Repeated manuscript entries keep separate source positions until results are mapped back to literary lines.
- Library version 2 stores distinct codes and corresponding zero-based sign-line numbers in `_canonicalSigns`. The current text supplies the positions of structural markers. The index narrows candidates using unconditional terms. Single signs use exact stored line numbers after a byte comparison to distinguish equal collation keys. Multi-sign searches check positions within candidates.
- With no safe term, no compatible index, no verified guard or a secondary read preference, the same sign semantics operate directly on the source stream. This can require a scan. Connection failures still propagate. Corpus uses the positional matcher per manuscript and has no persistent line index in this release.

## Query preparation and exact results

The Library and Corpus query factories resolve plain lowercase readings and numeric subscripts in one sign-list lookup per request. Only unique, non-splittable readings can bypass ATF parsing. All other literals use the parser, including slash and compound forms. The lookup sees edits and imports on the next request. Changing the standardization of a sign still requires regenerating affected source sign streams.

Use the [sign-list inspection and repair procedure](sign-list-maintenance.md) during a coordinated sign import. Check both collections before reopening. The canonical backfill alone cannot detect an obsolete reading in the source stream.

Library checks the caller's current scopes again before returning previews. Paginated MongoDB searches also compare the sign stream and line layout fingerprints, including lemma positions when relevant. A missing, inaccessible or changed item triggers a fresh selection with a single retry. Repeated conflicts fail closed. These checks cover selected rows and do not provide transactional isolation across pages. Combined queries require both criteria in the document and count the union of matching lines or line/variant pairs. Single-lemma AND queries avoid constructing a full vocabulary.

Library prepares normalized preview lines on first use. Each repository keeps up to 32 MiB of serialized line data in memory, keyed by a SHA-256 digest of the complete source line. A new process starts empty. No preview collection or migration is needed. The current result supplies the location, index, parser version, metadata, photo, matching lines and counts. A line edit produces a new key even when the canonical signs stay the same.

## Optional in-memory positional index

Set `EBL_SEARCH_SNAPSHOTS=1` on an isolated worker to evaluate the additional index. It is off by default. The Waitress application factory starts background builds for both Library and Corpus at worker startup. Importers and maintenance scripts that only create a context do not start these builds. Requests use MongoDB while their index is being built. Failed builds can retry on an eligible search after 30 seconds. Allow memory per worker for both indexes and the temporary cost of rebuilding them.

- The worker needs primary reads on a replica set, majority reads, and permission to watch each source collection. The build opens a change stream before scanning. The worker checks primary identity, majority progress and the stream before and after each indexed query. Each worker maintains its own stream and immutable index. Never copy a warmed index into another process.
- On the next eligible search, each worker rereads up to 16 changed IDs per batch and verifies the change stream again before publication. Inserts, deletes, line edits and changes in guest visibility update the affected entries. Library applies the guest filter again and restores the correct page order. For chapter insertions, MongoDB also sorts chapter metadata and returns the ordered IDs to preserve language-aware ordering. Unrelated description edits leave the index in place.
- Whole-document replacements, changes to sort fields, excessive churn and accumulated patch limits trigger a background rebuild. Each worker limits retained changes to a quarter of the original document count, with a minimum of 16 and maximum of 256. Concurrent requests can share a validation that began after they arrived. Waiting over 10 ms for the state lock or 100 ms for a validation triggers fallback to MongoDB. These limits do not bound database calls.
- For a warm cutover, wait for the worker log to show `Prepared positional index` for both collections before routing traffic. Startup does not block readiness. Preview lines are still prepared on demand. To populate the bounded preview cache, run common Library searches on each worker. Measure process RSS, p50, p95 and p99 with concurrent readers and edits, including fallback requests. Keep the flag off if worker memory or fallback load exceeds the deployment budget.
- Only paginated exact transliteration searches qualify. Guest Library pages recheck access during hydration. Scoped Library searches, combined lemma or metadata filters, complex canonical terms with embedded delimiters and page-only counts continue through MongoDB. The guarded Library pipeline uses first-line postings for eligible multi-sign queries and verifies each complete window.
- Both paths preserve the API fields and exact total counts. Unset the variable and restart workers to disable the memory indexes independently of the storage migration below.

## Comparing the production compiler and lexicon experiments

The [opt-in benchmark](../ebl/tests/transliteration/benchmark_lexicon.py) compares the parser, the production per-request lookup, a fixed sign cache and a precompiled experimental lexicon. Leave `EBL_SEARCH_SNAPSHOTS` unset to measure the MongoDB path. Record the sign indexes printed by the benchmark and compare them with the deployment. Set `LEXICON_CREATE_INDEX=1` for a separate run with the compound reading index on the disposable database.

Use the project's isolated pytest MongoDB setup, with no development or production connection. Run the benchmark serially from the repository root.

```sh
python -m pytest -q -s ebl/tests/transliteration/benchmark_lexicon.py
```

Set `LEXICON_ROUNDS=0` for the correctness pass alone. The default adds five measured rounds after warm-up. Each round runs 31 inputs on both routes with each compiler. Each version must agree on full responses and independently enumerated totals. The fixtures include 1,536 fragments, 81 restricted records and 96 chapters with two manuscripts each. The benchmark reports p50 and nearest-rank p95 separately for wildcard-only inputs and other queries. The timing includes API serialization and excludes startup, browser rendering and network latency. Increase the number of rounds for tail latency comparisons and repeat with representative data before drawing deployment conclusions.

## One coordinated deployment

The version 2 posting format is unchanged from the earlier PR draft. The write validator now checks distinct codes, strictly increasing BSON integer ordinals, source membership and complete coverage. If a draft version 2 guard was installed, remove it with that draft's `remove-guard` command while drained before installing this version.

Rehearse on an isolated copy using the actual MongoDB release and permissions. Save a restorable backup, the old application revision, collection options and indexes. Record baseline response IDs, counts, order and previews. Measure disk use, backfill time and write latency for long texts. The validator verifies postings on writes, including updates to unrelated fields.

1. Drain API traffic and stop all writers, importers and maintenance tasks. Keep them stopped until the validation below passes. The version 1 guard rejects version 2 writes.
2. If a version 1 guard exists, use the **old** release's `python -m ebl.io.fragments.canonical_index remove-guard`. Skip this when no guard exists. Stop for an unrelated validator. Never replace it manually.
3. Switch all code to this release while drained. Check the target of `MONGODB_URI` and `MONGODB_DB`. Run the following against the intended primary using the release environment.

```sh
python -m ebl.io.fragments.canonical_index inspect
python -m ebl.io.fragments.canonical_index backfill
python -m ebl.io.fragments.canonical_index inspect
python -m ebl.io.fragments.canonical_index create-index
python -m ebl.io.fragments.canonical_index prepare
python -m ebl.io.fragments.canonical_index reconcile
```

4. Resolve malformed, newer-version and conflicting rows before proceeding. Require a complete inspection with every scanned row current. Reconciliation installs the ready guard only after full coverage and index compatibility checks. A failed reconciliation leaves the index unavailable for reads.
5. Verify the API identity can inspect collection options and indexes. Inspect unhinted execution statistics for `kur` and a rare sign with the normal query collation and permission filters. Require the intended index in the winning plan and exact results on the same snapshot. Compare guest and restricted scopes, repeated signs, alternatives, gaps, multiline windows, compound signs, combined lemmas, deep pages, counts and previews. Check edit, delete, reimport and transaction rollback behavior. Record intentional corrections separately.
6. Reopen traffic to the new release once. Measure browser and API latency separately from MongoDB aggregation. Monitor scan warnings, failed writes, index size and slow queries.

## Rollback

Drain again. Use this release's `remove-guard` only for its own validator. Preserve any edits accepted since cutover. Restore compatible version 1 derived fields from the authoritative current signs before re-enabling version 1 indexing. The old backfill refuses newer versions. If immediate rollback is necessary, run the old release with its canonical reads disabled and its guard absent while rebuilding the old derived fields. Verify parity and writer compatibility before reopening. Never restore an old snapshot over intervening edits.
