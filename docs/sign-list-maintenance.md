# Rebuild search streams after a sign-list change

Use this offline procedure when a sign import or edit can change the canonical readings of stored text. Query compilation uses the current sign list immediately. Stored Library and Corpus streams can still encode old readings. The Library postings backfill reads existing streams, so it cannot repair that mismatch by itself.

## Prepare

1. Rehearse on an isolated copy. Back up the sign list, fragments, chapters, collection options and indexes. Record baseline search totals for affected readings.
2. Follow the [coordinated cutover](transliteration-search.md) for a storage upgrade. An old validator can reject the new postings. If an earlier draft validator is installed, use its own release to remove it while traffic is drained.
3. Drain API traffic and stop all editors, workers, importers and maintenance jobs. Keep them stopped until the final checks pass. Finish the sign-list import, then freeze the sign list. Confirm that `MONGODB_URI` and `MONGODB_DB` select the intended primary and database. Run these commands from the repository root in the release environment. The maintenance identity needs access to all relevant records, including restricted fragments and provenance data. Keep inspection logs private.

## Inspect without writing

```sh
python -m ebl.io.sign_streams fragments
python -m ebl.io.sign_streams chapters
```

Each command prints a `signList` SHA-256 digest of sign identifiers, readings, list numbers and Unicode assignments, followed by affected record identifiers and a final summary. Identical imports must produce the same digest for both targets before proceeding. Check the scanned counts against the expected collection sizes. A missing collection can report zero rows.

- A clean scan exits with status zero. A scan that finds stale or blocked rows exits with status one. A command error can also exit nonzero, so require a complete summary.
- Review stale rows and resolve all blocked rows before applying changes. A blocked row can have invalid stored text, unresolved readings, missing source data for an existing stream, or newer canonical metadata. The command preserves blocked rows. Fix the source or sign list and repeat inspection.
- The command uses the application serializers and sign visitors. Corpus streams follow manuscript order, including colophon and unplaced lines. Existing chapter signs are derived data and do not participate in source parsing.

## Apply reviewed changes

Set `SIGN_LIST_SHA256` to the reviewed digest. In a POSIX shell run

```sh
python -m ebl.io.sign_streams fragments --repair "$SIGN_LIST_SHA256"
python -m ebl.io.sign_streams chapters --repair "$SIGN_LIST_SHA256"
```

Each changed fragment gets its stream, sign revision and canonical postings in one write. Each changed chapter gets its manuscript streams and a new cache revision. The source tokens, access scopes, chapter lines and other editorial fields remain untouched. Compare-and-set filters check that the source and old derived fields still match inspection during that run. Each batch uses majority acknowledgement. The default batch size is 100. Lower it with `--batch-size` if storing large chapter updates.

The digest is checked before repair, before publishing batches and at completion. It does not lock the sign list. This is a sequence of per-document writes. An interruption, conflicting edit or changed digest can leave earlier writes in place. Keep traffic drained, investigate, and rerun both inspections. Repeat repair with the current reviewed digest until clean. To roll back a sign-list change, restore the previous sign list while drained and repeat this procedure against the current source text.

## Verify before reopening

1. Repeat both read-only scans. Require the reviewed digest, the expected document counts, all scanned records current and no blocked rows. For a storage upgrade complete the canonical index inspection and reconciliation in the cutover instructions.
2. Restart all API workers to clear memoized sign lookups and in-memory indexes. If aggregate sign export caching is enabled, expire the affected export entries or allow the configured 600-second timeout to elapse.
3. Compare newly resolved readings, removed readings, representative manuscript matches, restricted visibility, result order, exact counts and previews. Only reopen traffic after those checks pass.
