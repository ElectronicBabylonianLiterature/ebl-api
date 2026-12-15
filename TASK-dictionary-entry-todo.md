# TASK dictionary-entry: TODO

- [x] Word schema: `references`, `lad`, `dal`, `sadLabel`, `isGhostWord`,
  `derivedPatterns`, `corpusLinks`; forms take `origin` and `isGhostWord`
- [x] `WordOrigin` gains `LAD` and `DAL`
- [x] References hydrated on GET, stored with canonical ids on POST,
  unknown ids refused with 422
- [x] Ghost words and ghost forms left out of the lemma prefix search and
  of `list_all_words`
- [x] Pronunciation audio route (`GET /words/{id}/pronunciation`), audio
  deleted when a lemma changes
- [x] Lemma search performance commits (indexes, limited `/lemmasearch`)
- [x] Merge current master and resolve conflicts
- [x] `derivedPatterns` items carry their `group` index; no `null` entries
- [x] Remove added comments and the `zip(strict=...)` suppression
- [x] Split test files over 250 lines
- [x] Gates: format, lint, pyre, pyright, full tests, 100% coverage of
  changed files, flake8, mypy, qlty smells, lint-md
- [x] Run the service and exercise `GET`/`POST /words/{id}` and
  `GET /words/{id}/pronunciation`
- [x] Push and open the PR
- [x] Review of PR #868 (Sourcery, 9 findings): fixes, gates, service
  check, replies; see `TASK-dictionary-entry-review.md`
- [ ] Before merge: remove `TASK-dictionary-entry-*.md`
