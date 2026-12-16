# TASK sux-entry-data — log

## 2026-12-16, session 1

- Memory 4 200 MB available at start; no stale data.
- Read the Copilot and Claude gates (`/follow-instructions`).
- Relay: no unread answers, no open questions.
- Data repo head is now bd9845e55d (one commit after 887d049a1e: finding 324,
  headword parsing; touches the dataset, not the docs).
- Read prompt 1 (item 88), prompt 2 (signs, periods, tags) and the contract
  §3.2, §3.3, §3.7.
- Gap found beyond the two prompts: master also lacks `attingerNotes`
  (§3.3) and `attingerForms[].heading`/`form` (TASK-139); the contract says
  the schema must declare them. Added to the plan.
- The local data-prep checkout under `/workspaces/ebl-api-worktrees/` is
  1 248 commits behind and carries someone else's edits; left untouched.
- PR #868: only `ebl/dictionary`, corpus, app/context, shared fixtures. No overlap.
- Prompt 2 §6 is already built in ebl-frontend PR #835 (head 55088c82b7);
  nothing to deliver. Relay backlog empty, no repos mapped, no frontend
  session live.
- Downloaded the dataset at bd9845e55d (24 files, 23 985 documents) to
  `/home/codespace/ebl-api-scratch/sux-dataset-bd9845e/`. First fetch got
  only files 01–12 (assumed 12 files); listed the folder and fetched 13–24.
- Surveyed every key path: matches the contract; mark styles include `col`
  and `note` (left unvalidated, as master).
- Implemented domain (new modules marks, renderings, meanings; links gain
  `CompoundLink`, `Alias.rendering`) and schemas (mark, rendering, meaning
  schema modules); link resolution generic over `WordLink`/`CompoundLink`.
- Dropped-keys check (scratch script, load + dump + recursive diff): 23 985
  loaded, 0 load errors, 0 dropped keys, 0 changed values. First run failed
  with `No module named 'ebl'` (script outside the repo); rerun with
  `PYTHONPATH`.
- Tests: new factory module `sumerian_dictionary_entry.py`; new tests
  `test_sumerian_word_entry_data.py`, `test_sumerian_word_entry_route.py`;
  existing tests moved to the new types. First run: 1 failure (summary
  cuneiform now comes from the new `kala-g` key rendering, 𒆗); fixed the
  expectation. Sumerian suite: 201 passed.
- Gates: ruff format (4 files reformatted, then clean), ruff check clean,
  pyre `--sequential` 0 errors (lowest memory 3 727 MB), pyright on changed
  files 0 errors, flake8 clean, mypy: 0 errors in changed files (2 errors
  in untouched `auth0.py`/`ebl_ai_client.py`: `requests` stubs not
  installed in this environment), qlty smells `--include-tests` on changed
  files: none; whole repo HEAD vs origin/master (detached scratch worktree,
  removed): identical 47-file lists, no branch file listed.
- Live check: loaded `diri-g` (sux-001297), `kala-g` (o0031537), `a`
  (sux-000001) and their compounds/heads (32 documents) from the dataset
  into scratch DB `sux_live_check` on the local mongod; served the current
  tree with waitress on :8017 (`create_context`, reader user as in the
  tests). `GET /sumerian-words/sux-001297`: verb class I, divisions
  intransitive/transitive, 34 works, 8 aliases, 6 compounds with rendering
  parts (joined == spelling) and meanings, homonym resolved; headword note
  call 1083, notes 1083–1089. `GET /sumerian-words/o0031537`: key signs
  kala/sign, g/grammar; `ak-lu` doubtful; equivalents and periods in stored
  order; tags. Every stored key and value of both documents served
  unchanged. Search `?query=diri-g` returns summaries with cuneiform.
  Service stopped, DB dropped.
- Full suite (heavy.sh, 22 min, lowest memory 3 515 MB): 10 501 passed,
  1 failed, 2 skipped. The failure is
  `corpus/test_mongo_text_repository_stored_form.py::test_keys_that_look_like_operators_and_paths_are_stored_as_they_are`:
  the in-memory mongod 4.4 refuses `$slice` as a stored field name. Not
  this change (corpus only, from #827, imports no Sumerian code); it fails
  alone the same way. Left for the review to record as pre-existing.
- A grep with `-n -B5` was refused by the memory hook (read as pytest-xdist
  `-n`); split the command.
- Coverage: `ebl/sumerian_dictionary` and `ebl/tests/factories` at 100 %
  (201 passed).
