# TASK dictionary-entry: work log

## Steps

1. Added the new word fields to `WordSchema` and `FormSchema`, the new
   origins, reference hydration and canonicalisation in `Dictionary`, and
   the ghost-word filters, with tests.
2. Ran the tests against a local MongoDB replica set; dictionary tests pass.
3. Merged `origin/master`. Conflicts in the dictionary service, word schema,
   word repository, bootstrap, fixtures, repository tests and the corpus
   lemma matcher. Master had moved the changelog into the repository
   (`save_word`) and the lemma search pipeline into its own module, so the
   reference handling and the pronunciation deletion were re-applied on top
   of master's `update` and `correct_proper_noun`, and the ghost filters were
   moved into `lemma_search_pipeline.py`.
4. Made `derivedPatterns` a list of objects with a `group` index instead of
   a list parallel to `derived` with `null` placeholders, to meet the
   one-type-per-array rule.
5. Removed comments and docstrings added on this branch, and replaced the
   `zip(..., strict=True)` with its `pyre-ignore` by indexed access.
6. Split four test files that were over 250 lines.

7. Reduced the parameters of two pronunciation tests (qlty
   `function-parameters`) with a `dictionary_with_audio` fixture.
8. Replaced the `ids[offset : offset + 200]` slice in `find_many` (flake8
   E203) with a `_batch` helper.
9. Gates run: ruff check, ruff format, pyre (no errors), pyright on the
   changed files (0 errors), flake8 `--max-line-length=120` (clean), mypy on
   the changed files (no issues), qlty smells `--include-tests` on the
   changed files (no findings) and on the whole repository at HEAD and at
   `origin/master` (same findings, none added), markdownlint on the task
   files (0 errors).
10. Ran the service (waitress, local MongoDB, a scratch database and a
    locally signed client-credentials token) and exercised the routes:
    `GET /words/all` leaves out the ghost word; `GET /words?lemma=pa` leaves
    it out too; `GET /words/{id}` returns the references with their
    bibliography documents; `POST /words/{id}` with the hydrated references
    gives 204/200, stores the references without documents and writes one
    changelog entry; an unknown reference id gives 422; a POST without a
    token gives 403; `GET /words/{id}/pronunciation` gives 404 without audio,
    200 `audio/mpeg` with `Cache-Control: public, max-age=604800` after the
    audio is stored, and 404 again after a lemma change. The scratch
    database was dropped.

11. Switched the served voice to version N, Eka (`ka-GE-EkaNeural`) reading
    eBL's IPA in Georgian script, at the user's request: `PRONUNCIATION_ENGINE`
    is now `azure ka-GE-EkaNeural -15% ipa2geo-1 16k32k`. The audio batch is
    re-rendered with that engine in ebl-api-data-preparation; the
    pronunciation tests pass (21).

12. Full suite with the CI environment: 10,213 passed at first; the 260
    failures were all environmental (`AUTH0_PEM` not set, no `djpeg`, the
    temporary replica set without `PYMONGOIM__MONGO_VERSION`) and pass once
    CI's variables and `libjpeg-turbo-progs` are in place. Coverage of the
    changed source files: two lines were uncovered
    (`Bibliography.find_documents([])` and references without a
    bibliography); tests added, now 100%.
13. At the user's request: `createdFrom` `{source, note}` (the source that
    created a word new in eBL) and per-word labels `words` in
    `derivedPatterns` items, for the nominal pattern on a derived word's
    page. Schema tests added; gates rerun on the changed files.

## Errors and recoveries

- This file and the TODO were created late, after the code was written and a
  first commit was made: the repository instructions were read only after
  that. The remaining steps follow them.
- A first commit was made before the instructions were read; the user had
  asked for the PRs, so commit and PR are authorised, but the gates were run
  afterwards and fixes go in a follow-up commit.
- A form `origin` declared with `ValueEnumField` broke the dump/load round
  trip; it is a list of strings validated with `OneOf`.
- A parametrize over `TEXT.genre` (a random factory value) gave each xdist
  worker a different test list; it is now a boolean parameter.
- Pyright reported errors on `schema.dump`/`load` results in
  `test_word_schema.py` and a parameter name mismatch on
  `MongoWordRepository.create`; both fixed.
- The first full test run crashed the local MongoDB with "Too many open
  files" (the suite creates many databases). It was restarted at the hard
  limit (20000) with `minSnapshotHistoryWindowInSeconds=0`, as CI does, and
  the suite was run again with two workers.
- The first service run failed: `SENTRY_DSN=https://test@sentry.io/test` is
  not a valid DSN for this Sentry SDK; the check ran with an empty DSN.
- The first POST in the service check gave 400 because the seeded word had
  no `derivedFrom`; the test document was fixed, not the code.
- qlty is not installed in this environment; `qlty.sh` was allowed and the
  binary was taken from the GitHub release.
