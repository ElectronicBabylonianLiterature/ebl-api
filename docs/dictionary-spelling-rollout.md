# Dictionary spelling rollout

This release stores a spelling revision when an editor changes a dictionary
entry's spelling or forms. The API checks that revision on subsequent edits.
The paired frontend refreshes the form from the saved word.

## Before deployment

- Confirm the API database supports transactions. On a disposable or staging
  database, use the deployed application's database role to verify that it
  can initialize and update `dictionaryWriteLocks` and commit a word and its
  changelog entry in one transaction. This lock also applies to ordinary word
  edits and proper-name creation.
- With the approved database configuration, inspect the indexes using
  `python -m ebl.dictionary.infrastructure.word_spelling_indexes`.
  Once approved, use `--apply` to create the two non-unique collated indexes.
  Confirm the spelling query uses the indexes before opening editing.
- Identify a rollback build that accepts and preserves `spellingRevision`
  and enforces stale-write checks. A build from before this API change lacks
  that contract.

## Deployment

1. Ask dictionary editors to finish saving and close open editing forms.
   Pause dictionary edits and proper-name creation during the cutover.
2. Deploy the API. Verify batch lookup with a comma-bearing ID. Verify two
   successive spelling edits in staging using each returned revision.
3. Deploy the paired frontend. Have editors reload before resuming dictionary
   writes. A tab still running the old UI can receive a 409 after its first
   spelling save because it retains the previous revision.

## Recovery

Before any revision-bearing write, both components can be rolled back
together. Once revisions are stored, the old API can return the field on a
read and reject it on a later write. Reloading alone cannot repair that
version mismatch. Pause dictionary writes and deploy a revision-compatible
rollback build or fix forward. Preserve the stored revision, stable dictionary
IDs, and changelog during recovery.
