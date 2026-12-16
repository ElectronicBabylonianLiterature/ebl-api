# TASK sux-entry-data — TODO

Chain `sumerian-dict`, session 1. Branch `sumerian-dictionary-entry-data`.
Sources: ebl-api-data-preparation `attinger-dictionary-import` at bd9845e55d
(prompt 1 item 88, prompt 2 signs/periods/tags, handoff §3.2, §3.3, §3.7).

## Investigate

- [x] Read both prompts and the contract §3.2, §3.3, §3.7
- [x] Compare with master `ebl/sumerian_dictionary/`
- [x] Check PR #868 for overlap with shared dictionary code
- [x] Check ebl-frontend backlog for prompt 2 §6; deliver if missing
- [x] Fetch the current dataset (scratch) to check field shapes

## Implement (plan)

- [x] Signs per spelling: SignCandidate (+ listNumber), SignPosition (+ gloss),
      SignedRendering, variant `signs`, Epsd2BaseRendering (`doubtful`);
      delete SignEntry/SignSpelling and the flat `signs`
- [x] AttestationPeriod `{name, epsd2, ebl}`
- [x] Epsd2Form `tags`: FormTag, FormTagCode (`meaning`, `label`)
- [x] attingerForms `heading`, `form`, `noteCalls` (PartNoteCall)
- [x] attingerNotes: AttingerNote `{id, number, field, text{text, marks}}`
- [x] headword `noteCalls` (NoteCall)
- [x] Meaning tree: Division, SenseGroup, Sense, TreeAttestation, PartMark,
      PartNoteCall, NoteCall; Work, WorkReferences; attingerVerbClass
- [x] PrintedRendering with `parts` (RenderedPart) on Alias and CompoundLink
- [x] compounds/nameCompounds become CompoundLink[]; link resolution keeps
      rendering and meanings
- [x] Equivalents in stored order (no re-sort) — test on the entry route
- [x] Factory + tests: round trip, no dropped keys, period string refused,
      document without `signs` loads, parts join == spelling
- [x] Files under 250 lines

## Verify

- [x] Dropped-keys check over every dataset document (0 expected)
- [x] Run the service and exercise the entry and search routes
- [x] Gates via heavy.sh one by one: format, lint, pyre --sequential,
      pyright, tests, coverage 100 % on changed, flake8, mypy, qlty
      (full suite: 1 pre-existing corpus failure, see the log)

## Wrap up

- [ ] /wrap-up: commit, push, open the PR into master
- [ ] /pr-review round (document only)
