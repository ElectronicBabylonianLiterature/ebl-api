# TASK erasure-divider: log

- Created branch `claude/erasure-divider-spacing` from `origin/master` (1f98024) and cherry-picked da69bc5 → 75290f2.
  Changes: `ebl/transliteration/domain/atf_visitor.py`, `ebl/tests/transliteration/test_text_line.py`.
- Earlier, on the session branch: a test case with a line break inside an erasure (`°|\°`) was dropped, because the
  grammar refuses that form; it was never part of the fix.
- Line count: the new test made `test_text_line.py` 256 lines (gate: 250; master 240). Error recovered: the test
  moved to a new file `test_text_line_erasure_divider.py` (18 lines); `test_text_line.py` restored to master.
- ruff check: passed. ruff format --check: failed on `atf_visitor.py` (a method signature split over three lines that
  fits on one); recovered with `ruff format`, then passed. flake8 --max-line-length=120: passed.
- pyre check: no type errors.
- pytest (new test, test_text_line, test_parse_erasure) with coverage of `atf_visitor`: 59 passed; missing lines 112,
  115, 153 are not touched by this change; every changed line is covered.
- qlty: not installed and the repo has no qlty config (kept in qlty Cloud, no login here). Ran qlty 0.682.1
  `smells --include-tests` on the two changed files in a temporary worktree with `qlty init` defaults (not added to
  the repo): no findings. The project's own Cloud thresholds could not be applied.
