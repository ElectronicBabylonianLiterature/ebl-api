# TASK erasure-divider: TODO

- [x] Branch `claude/erasure-divider-spacing` from `origin/master`, cherry-pick da69bc5 only
- [x] Line count ≤ 250 for changed files
- [x] ruff check / ruff format --check
- [x] flake8 --max-line-length=120 on changed modules
- [x] pyre (task type)
- [x] pytest on changed modules with coverage of touched lines
- [x] full test suite (CI on #880: all 25 checks passed; local run timed out)
- [x] qlty smells --include-tests on changed files
- [x] Push branch and open PR (#880) (user asked: "create a PR about this only")
- [ ] Remind: remove TASK-erasure-divider-*.md before merge
