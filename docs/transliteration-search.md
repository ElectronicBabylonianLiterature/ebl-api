# Transliteration search

This release replaces sign matching for Library, Corpus, the chapter list and passage detail in one cutover. It preserves the HTTP fields, the ATF parser and sign standardization. The sign matcher has no regex execution path or rollout switch. The old `EBL_CANONICAL_SIGN_READS` setting can be removed.

## Match rules

- A reading resolves through the sign list. A sign repeated on a single line counts once for a single-line search. Slash readings share one position, including when a second sign follows. The match for `kur ma` can therefore start at `kur/ma ma`.
- `?` consumes one position and `*` consumes one or more positions. Both stay on their line. `[a|b c]` chooses between sequences of different lengths. Empty branches and nested choices are invalid.
- Multiple query lines must match consecutive sign lines in one stream. Summary counts include overlapping starts. Detail views display non-overlapping passages. Corpus deduplicates matching line and variant pairs across manuscripts.
- Library version 2 stores distinct codes and corresponding zero-based sign-line numbers in `_canonicalSigns`. The current text supplies the positions of structural markers. The index narrows candidates using unconditional terms. Single signs use exact stored line numbers after a byte comparison to distinguish equal collation keys. Multi-sign searches check positions within candidates.
- With no safe term, no compatible index, no verified guard or a secondary read preference, the same sign semantics operate directly on the source stream. This can require a scan. Connection failures still propagate. Corpus uses the positional matcher per manuscript and has no persistent line index in this release.

## Sign lexicon experiment

The API currently resolves literal readings through the normal ATF parser and sign repository. The precompiled lexicon lives in [the opt-in API benchmark](../ebl/tests/transliteration/benchmark_lexicon.py). Its fixed sign snapshot and temporary method replacements run only inside pytest. The lexicon translates unambiguous readings to canonical signs. It does not expand lemmas or change query syntax.

Use the project's isolated pytest MongoDB setup, with no development or production connection. Run the benchmark serially from the repository root.

```sh
python -m pytest -q -s ebl/tests/transliteration/benchmark_lexicon.py
```

Set `LEXICON_ROUNDS=0` for the correctness pass alone. The default adds five measured rounds after warm-up. Each round runs 31 inputs on both routes with positional matching alone, cached sign lookups, and precompiled readings. Each version must agree on full responses and independently enumerated totals. The fixtures include 1,536 fragments, 81 restricted records and 96 chapters with two manuscripts each. The timing includes API serialization and excludes startup, browser rendering and network latency.

### Work remaining before release

1. Move the safe literal lookup from `TrialLexicon` into the query compiler through an explicit dependency. Share one immutable snapshot per sign-list revision across factories. Check both `Context.get_transliteration_query_factory` and the separate text search construction in `ebl/corpus/web/bootstrap.py`. Keep the parser for complex input, including compound signs. Preserve repository handling of ambiguous readings and missing subscripts. Explicit null and absent fields can resolve differently.
2. Define how imports publish a new sign-list revision, replace snapshots in all workers and keep the indexed sign streams consistent. Test refresh failures and edits during refresh. Never use a stale snapshot to serve a newer revision.
3. Replay representative transliterations on an isolated development snapshot, including short common readings, rare signs, alternatives, multiline windows, wildcard-only queries, combined lemma filters and deep pages. Compare permissions, order, matching lines, previews, exact totals and p50/p95 times. Profile broad candidate sets and Corpus manuscript scans separately. Benchmark a persistent Corpus index before deciding its storage and update costs.
4. Rehearse the migration and rollback below before a single coordinated cutover. The prototype measurements do not establish production latency.

## One coordinated deployment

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
