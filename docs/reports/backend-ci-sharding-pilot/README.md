# Backend CI sharding pilot

The pilot runs four covered CPython 3.11 shards, four uncovered CPython 3.12
shards and three uncovered PyPy 3.11 shards. Each shard uses two xdist workers
and a fresh MongoDB replica set. The PR Docker build runs alongside the test
jobs. The production image still requires a master push and successful
validation.

## Local results

| Test lane | Single job | Shard range | Slowest-shard savings |
| --- | ---: | ---: | ---: |
| CPython 3.11 covered | 25m 07s | 10m 15s–12m 45s | 12m 23s (49.3%) |
| CPython 3.12 uncovered | 17m 56s | 7m 43s–9m 40s | 8m 16s (46.1%) |
| PyPy 3.11 uncovered | Unmeasured | 21m 09s–23m 12s | Unmeasured |

The warm cache-only Docker build took 2m 55s and finished within the CPython
3.12 test interval. The local pilot exceeded the 12-minute target. Test
shards within each interpreter ran concurrently. Interpreter groups shared
one host and were timed in separate batches.

Each interpreter ran all 10,302 local test identities. The 30,905 phase
outcomes and 10,303 unique JUnit cases matched the earlier local CPython
baselines, including skips and expected failures. There were no worker
restarts. The covered run reported the same 687 files and 26,800 executable
lines as the baseline. Its raw and normalized reports differed on one
thumbnail call because the existing test factories use randomized bounding
boxes. Six repetitions with controlled seeds reproduced both outcomes. The
deterministic regression test added in this change covers the resize
directly. Its separate coverage output restored exact parity when combined
with the original shards.

The reference GitHub run finished in 41m 19s and used a merge checkout
with three additional cases inherited from master. A local reconstruction
accounted for all three additions. Extrapolating the local covered test time
with the reference's 2m 10s of setup and other non-test work gives 14m 55s,
before queueing, transferring artifacts or running the aggregate check.
Local PyPy spent 81% of its recorded worker time in setup while the three
replicas shared the Docker VM's disk. There is no paired local PyPy baseline.
The CPython speedup almost doubled combined pytest job time. Hosted gains,
queue time, and three-trial replication remain unmeasured.
[Reference CI run](https://github.com/ElectronicBabylonianLiterature/ebl-api/actions/runs/48616296594)

The timing files describe the trial at
`f96d8a17459ace3dcc7c0705e756eca280c968c1` with the three fixture changes in
this PR. The published workflow uses the same module weights and adds the
deterministic thumbnail case. The trials used Ubuntu 24.04, CPython 3.11.15,
CPython 3.12.3, PyPy 7.3.23, and MongoDB 7.0.48. The largest pytest
process tree measured 1.26 GiB, 1.28 GiB and 3.37 GiB respectively.
[Results JSON](results.json) · [Results CSV](results.csv) ·
[Environment](environment.json)

## Reproduce the shard checks

Install the project's locked dependencies for the desired interpreter.
Start a fresh local MongoDB replica set using the main workflow's test
configuration for every shard, and configure its test-only environment.
Use the same checkout path for all coverage shards and the aggregate.
The example shows the covered lane. Repeat the command with indices 1
through 4.

```bash
poetry run python -m ebl.tests.downloader
export GITHUB_SHA="$(git rev-parse HEAD)"
root="$(mktemp -d)"
index=1
output="$root/shard-3.11-$index"
export COVERAGE_FILE="$output/.coverage"
poetry run python -m pytest -x -n 2 --max-worker-restart=0 \
  -p scripts.ci_shards --ci-shard "$index" --ci-shard-count 4 \
  --ci-shard-profile scripts/ci_profiles/cp311.json \
  --ci-shard-output "$output" \
  --cov=ebl --cov=scripts --cov-report= --junitxml="$output/junit.xml"
```

After all four shards have reported, verify the collection against the exact
tested revision and combine their coverage.

```bash
unset COVERAGE_FILE
poetry run python -m scripts.verify_ci_shards \
  "$root" 3.11 4 "$GITHUB_SHA" --workers 2 --coverage-output coverage.xml
actionlint .github/workflows/main.yml
```

For CPython 3.12 and PyPy use `scripts/ci_profiles/cp312.json`, the respective
lane names and shard counts, and omit the coverage flags. Revert the pilot
commit to restore the previous workflow. The package and BuildKit cache keys
retain their [independent invalidation rules](../../ci-performance.md#caches).
