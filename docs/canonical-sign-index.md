# Library canonical sign index

The embedded multikey index supplies candidates for an exact, single ABZ sign.
The regular Library pipeline still checks the sign expression, permissions, line
positions, counts, and ordering. The Corpus continues to use its existing
storage, including the chapter-line repository introduced in PR 846.

## Storage and compatibility

Repository create, bulk create, transliteration update, and the JSON importer
derive candidates from the serialized `signs` string. A hash of that string
identifies its content revision. Each document records the same revision and
extractor version alongside the sorted, distinct candidate codes. Lemmatization,
permissions and other updates that leave signs alone preserve those fields.
The raw public fragment export excludes internal storage fields.

Version 1 collects ABZ substrings as a conservative superset, including slash
alternatives and compound signs. Only the exact compiler output for one ABZ
token has an accelerated route. The authoritative expression removes false
positives. A compiler change that affects these assumptions requires another
compatibility version and reconciliation. Wildcards, sequences and multiline
queries use the regular pipeline. A null or absent sign stream has no candidates.
Backfill checks the stored BSON type. Non-string legacy data, including
JavaScript and symbols, blocks reconciliation until its owner repairs it.
Backfill also preserves numeric extractor versions newer than its own,
including versions stored as doubles or decimals.

## Rollout

1. Deploy all fragment writers with revision maintenance enabled. Leave
   `EBL_CANONICAL_SIGN_READS` unset. Drain old API processes and import jobs.
   Identify external raw writers and deploy the same derivation for sign edits.
   Application accounts must not bypass MongoDB document validation.
2. Verify both `MONGODB_URI` and `MONGODB_DB`. Run the following module from the
   backend Dev Container with `inspect` to print coverage without writes.

   ```sh
   poetry run python -m ebl.io.fragments.canonical_index inspect --batch-size 100
   ```

3. Run the same command with `backfill`. The default batch is 100 documents
   and the maximum is 1,000. Only the ID, signs and derived fields are loaded.
   Each conditional write compares the exact source, revision and previous
   canonical data using simple collation. A conflicting source edit increments
   the conflict counter. Progress includes a completed `after` ID as extended
   JSON. Use `--after '"K.1"'` to continue or restart from the beginning.
   `--limit` bounds one run. Repeat inspection from the beginning to pick up
   conflicts or documents inserted below a restart point.
4. Run `create-index`. Provision disk capacity for the derived fields and
   multikey index and monitor write latency. Index creation is explicit.
5. Run `prepare` to install a strict error-mode collection validator. It verifies
   the version, revision agreement and candidates against the current source
   even for direct database writes. The validator compares the two stored revision
   values. It cannot recompute their SHA-256 digest. A raw edit that only reorders
   the same candidate codes can pass with an obsolete digest. Candidate membership
   remains correct. Route every sign edit through a revision-aware writer and run
   reconciliation after externally managed imports to verify content hashes.
   The command refuses to overwrite an unrelated
   validator or enable this path on a non-simple default collection collation.
   Backfill again if a legacy document was introduced before preparation.
6. Run `reconcile` to scan all source documents while this guard is active.
   Publication requires complete version-compatible data and the collated index.
   Maintenance requires primary read preference. On replica sets the CLI repeats
   the strict preparation with majority acknowledgement, scans majority-committed
   data in the same causal session, and majority-acknowledges readiness. This
   prevents an election from rolling back rows the coverage check relied on.
   An interruption before publication leaves reads on the regular pipeline.
   Serialize collection administration, restores and validator changes with
   this procedure. Normal revision-aware writes may continue.
7. Run shadow requests against two otherwise identical application instances.
   Leave one allowlist empty and enable selected codes on the second, e.g.
   `EBL_CANONICAL_SIGN_READS=ABZ13`. Compare complete paginated HTTP responses,
   identities, locations and permissions for each allowed code and workload.
8. Enable the validated codes selectively. Monitor HTTP latency, plan choice,
   examined documents and keys, storage growth, and rejected fragment writes.
   Each eligible request checks current collection options and index metadata.
   Connections that can read a secondary always use the full Library pipeline
   because a lagging secondary can predate readiness on the primary.
   The reader compares the key and all effective collation options, including
   strength and case handling, with the settings used by the Library query.
   An incompatible or missing index, an unpublished guard, a non-primary read
   preference or unavailable metadata privileges select the full Library pipeline.
   For eligible searches the application logs each fallback reason at most once
   per minute per process. A connectivity failure during metadata inspection
   propagates immediately so the same request does not wait on a second database
   operation.

## Rollback and maintenance

Clear the allowlist and restart or drain all accelerated readers **before**
removing validation, restoring a database, changing collection identity,
permitting writes that bypass validation, or rolling back to old writers. The
metadata check and subsequent aggregation are separate commands. Privileged
database maintenance must wait for requests already in flight. Leaving the
index and derived fields in place permits ordinary reads to continue. A restore
needs a fresh guard preparation and full reconciliation before enabling reads.
The write guard also rejects old writes after a binary rollback. Remove the
owned validator explicitly only after draining readers and confirming collection
ownership. Preserve any other collection controls.

This workflow uses per-document atomic writes on standalone and replica-set
MongoDB. It introduces no multi-document publication transaction or external
search service. The current deployment leaves persistent preview caching off.
