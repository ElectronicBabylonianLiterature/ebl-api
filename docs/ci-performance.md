# Backend CI performance

CI runs the complete pytest suite on CPython 3.11, CPython 3.12 and
PyPy 3.11. The CPython lanes each use four shards, PyPy uses three, and
each shard has two xdist workers. All workers see the same full collection
before selecting whole modules. The existing per-interpreter checks reject
failed or missing shards, missing workers and mismatched test identities.
CPython 3.11 combines coverage from every successful shard into the
normalized `coverage.xml` used by the existing Qlty upload.

Both CPython lanes run each disposable MongoDB data directory on a capped
6 GiB `tmpfs` with an 8 GiB container limit and a 2 GiB WiredTiger cache. Each
job uses a replica set and two pytest workers and reports filesystem usage
and MongoDB peak memory when available. Delete a lane's `mongodb_tmpfs`
matrix entry to restore its disk-backed storage.

## Caches

- The PyPy lane restores pip's download and wheel cache and Poetry's package
  metadata and artifact caches before bootstrapping Poetry under PyPy. The
  key includes the runner distribution and architecture, resolved interpreter
  and ABI, pip and Poetry pins, dependency inputs, native package versions,
  and compiler versions. Installation and the codec and ABI checks run on
  every job. A successful install and verification can populate a cache
  miss. Installed environments are created fresh.
- Docker reads BuildKit's `ebl-api-linux-amd64-v1` cache for the current UTC
  ISO week. The weekly rotation refreshes APT and other network inputs on
  the first build after rollover. A master push can export layers into that
  scope. PR builds start alongside testing and can read layers already
  available from master. The existing Docker check requires a successful
  PR build and test matrix. Registry login and image publication require a
  master push and a successful test matrix. PR builds are cold until master
  has populated the week's cache.

Increment `pypy-packages-v1` in the workflow to discard the current PyPy
cache generation. The lockfile, project dependency configuration, interpreter,
and native inputs invalidate it automatically. To reset the Docker cache
before the next weekly rotation, increment `ebl-api-linux-amd64-v1` in
`Select weekly Docker cache scope`. BuildKit also invalidates layers when
their inputs change.

## Local measurements

| Experiment | First run | Second run | Saved |
| --- | ---: | ---: | ---: |
| Covered CPython 3.11 MongoDB storage | 40m 07s | 25m 07s | 14m 59s (37.4%) |
| CPython 3.12 coverage | 38m 42s | 30m 12s | 8m 30s (22.0%) |
| CPython 3.12 MongoDB storage | 30m 12s | 17m 56s | 12m 16s (40.6%) |
| PyPy package caches | 4m 31s | 18s | 4m 13s (93.5%) |
| BuildKit layer cache | 8m 45s | 3m 28s | 5m 17s (60.4%) |

The coverage pair ran covered then uncovered and matched 10,302 collected test
identities and outcomes. Both workers finished and peak pytest memory was
about 2.5 GiB. Local `-n auto` selected 12 workers and exhausted MongoDB's
file limit. The cache comparisons ran cold then warm. PyPy timings include
Poetry bootstrap and project install. Docker timings include local image
load. Three-trial replication is incomplete. Hosted cache transfers, image
export, and end-to-end CI savings require separate measurement.

The CPython 3.12 storage comparison matched all 10,302 test identities and
outcomes with two workers. Its RAM-backed MongoDB container peaked at 4.97 GiB.
The full comparison used one earlier disk baseline with different container
memory limits. A separate fresh-replica sample measured 30.5–39.4% savings
across two disk comparisons. These timings are local measurements.

The covered CPython 3.11 pair matched all 10,302 test identities and outcomes.
Raw and normalized coverage locations matched across 687 reported files,
including 26,437 covered statements out of 26,800. Both replicas were fresh
and used the same memory and cache limits. The RAM-backed MongoDB container
peaked at 3.20 GiB. This was one full pair on Ubuntu 20.04. Hosted savings
for this lane remain unmeasured.

The [sharding pilot](reports/backend-ci-sharding-pilot/README.md) records
the four/four/three measurements, correctness checks and rollout limits.

## Reproduce locally

Use a clean checkout with Git metadata and the locked dependencies. To check
the workflow, run `actionlint .github/workflows/main.yml`.

For a PyPy install comparison, select the workflow's pinned PyPy version and
install the native prerequisites from the workflow. Set `PIP_CACHE_DIR` and
`POETRY_CACHE_DIR` to empty directories outside the checkout. Run these
commands with PyPy as `python`, then repeat in a fresh tooling and project
environment using the same two cache directories. Put the tooling environment's
`bin` directory on `PATH` with `VIRTUAL_ENV` unset, so Poetry creates the
project `.venv`.

```bash
python -m pip install 'pip==26.2.1'
python -m pip install --retries 10 --timeout 100 'poetry==2.4.1'
poetry install --no-root --with dev
poetry run python scripts/verify_pillow_codecs.py
poetry run python - <<'PY'
import platform
from PIL import Image

print(platform.python_implementation(), Image.core.__file__)
PY
```

For a coverage comparison, use the same CPython version and a disposable
local replica set with the settings from `Start MongoDB replica set` in the
workflow. Set the workflow's test-only environment values explicitly and
download the test fixtures with `poetry run python -m ebl.tests.downloader`.
Run the two configurations sequentially with the same dependencies.

```bash
export MONGODB_URI='mongodb://localhost:27017/?replicaSet=ebl-test'
export MONGODB_DB=ebltest
poetry run pytest --cov=ebl --cov=scripts --cov-report term --cov-report xml \
  -x -n 2 --junitxml=covered.xml
poetry run pytest -x -n 2 --junitxml=uncovered.xml
```

For a storage comparison, run the same pytest command against fresh replicas
in both trials. Use the covered command for CPython 3.11. Apply `--memory 8g`
before the Mongo image name and
`--wiredTigerCacheSizeGB 2` after it in both invocations. Add
`--tmpfs /data/db:rw,size=6g` before the image name for the RAM-backed trial.
Compare JUnit outcomes and check `/data/db` usage and container memory after
each run. For covered runs, compare exact measured and normalized source
locations against the disk-backed baseline.

For Docker, use a fresh `docker-container` builder and an empty local cache
destination for the cold build. Apply a code-only change and use a second
fresh builder for the warm build. Keep the base image digest and dependencies
the same. Use the same `--load` setting and run the codec verifier and an API
import in each image.

```bash
cache_dir=$(mktemp -d)
docker buildx create --name ci-cold --driver docker-container
docker buildx build --builder ci-cold --load -t ebl-ci:cold \
  --cache-to "type=local,dest=$cache_dir,mode=max" .
```

After the code-only change, run the warm build and check both images.

```bash
docker buildx create --name ci-warm --driver docker-container
docker buildx build --builder ci-warm --load -t ebl-ci:warm \
  --cache-from "type=local,src=$cache_dir" .
codec_script="$PWD/scripts/verify_pillow_codecs.py"
for tag in cold warm; do
  docker run --rm --network none --entrypoint poetry "ebl-ci:$tag" \
    run python -c 'import ebl.app'
  docker run --rm --network none --entrypoint poetry \
    --mount "type=bind,src=$codec_script,dst=/tmp/verify.py,readonly" \
    "ebl-ci:$tag" run python /tmp/verify.py
done
```

## Rollback

Revert the sharding pilot commit to restore the single test job per
interpreter and the sequential Docker job. The earlier storage and package
cache optimizations are in separate commits.

Remove the PyPy cache steps or Docker cache inputs independently to revert
caching. To restore coverage on CPython 3.12, set its `coverage` matrix field
to `true`. If the worker bound causes a regression, adjust `PYTEST_WORKERS`
and validate MongoDB load and file usage before increasing it.
