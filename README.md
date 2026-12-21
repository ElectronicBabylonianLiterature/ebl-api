# Electronic Babylonian Library API

![Build Status](https://github.com/ElectronicBabylonianLiterature/ebl-api/workflows/CI/badge.svg?branch=master)
[![Test Coverage](https://api.codeclimate.com/v1/badges/63fd8d8e40b2066cb42b/test_coverage)](https://codeclimate.com/github/ElectronicBabylonianLiterature/ebl-api/test_coverage)
[![Maintainability](https://api.codeclimate.com/v1/badges/63fd8d8e40b2066cb42b/maintainability)](https://codeclimate.com/github/ElectronicBabylonianLiterature/ebl-api/maintainability)
[![Code style: black](https://img.shields.io/badge/code%20style-black-000000.svg)](https://github.com/psf/black)

## Table of contents

* [Documentation](#documentation)
* [Map artifact utilities](#map-artifact-utilities)
* [Setup](#setup)
* [Development](#development)
* [Running the application](#running-the-application)
* [Updating data](#updating-data)
* [Acknowledgements](#acknowledgements)

## Documentation

The [backend documentation](https://github.com/ElectronicBabylonianLiterature/generic-documentation/blob/master/backend-docs/README.md)
contains the detailed reference material:

* [Data model and storage](https://github.com/ElectronicBabylonianLiterature/generic-documentation/blob/master/backend-docs/02-data-model.md)
  — collections, media ownership, indexes, and chapter cache state.
* [API contract](https://github.com/ElectronicBabylonianLiterature/generic-documentation/blob/master/backend-docs/03-api-contract.md)
  — endpoints, authorization, media reads, map locations, and findspot filters.
* [Lifecycle and compatibility](https://github.com/ElectronicBabylonianLiterature/generic-documentation/blob/master/backend-docs/04-lifecycle-and-compatibility.md)
  — coordinated backend/client rollouts and mixed-version requirements.
* [Operations](https://github.com/ElectronicBabylonianLiterature/generic-documentation/blob/master/backend-docs/05-operations.md)
  — cache recovery, media preparation/migration, and findspot index deployment.

## Map artifact utilities

Run the offline generators as modules from the repository root:

```sh
poetry run python -m scripts.maps.generate_findspot_map_artifacts \
  --site ASSUR --source-revision <revision>
poetry run python -m scripts.maps.build_frontend_transfer_archive \
  --output /tmp/map-artifacts.tar.gz
```

Curation reports are versioned JSON. Keep unresolved template rows when
submitting reviewed assignments. Site membership is checked against the
versioned canonical findspot snapshot independently of the source spreadsheet.
The transfer archive contains metadata; consumers supply GeoJSON satisfying
the polygon ID and geometry checksum contract in `ARTIFACT_MANIFEST.json`.
Per-site summaries distinguish `unresolvedCount` from `conflictCount`;
`pendingCurationCount` is their sum and counts all rows awaiting curation.

## Setup

This project uses [Dev Containers](https://containers.dev/) to provide a
consistent, pre-configured development environment. Dev containers
automatically handle all dependencies including Python, MongoDB, Poetry,
Task, and the Rust compiler.

### Prerequisites

#### Cloud Development

* [GitHub Codespaces](https://github.com/features/codespaces)

#### Local Development

* [Docker Desktop](https://www.docker.com/products/docker-desktop) (or
  Docker Engine + Docker Compose)
* [VS Code](https://code.visualstudio.com/) with the [Dev Containers extension](https://marketplace.visualstudio.com/items?itemName=ms-vscode-remote.remote-containers)

### Getting Started

1. **Open in Dev Container**:
   * In VS Code: Click "Reopen in Container" when prompted, or run
     "Dev Containers: Reopen in Container" from the Command Palette
   * In GitHub Codespaces: Create a new codespace from your repository

   Before the container is built, `.env` is created automatically from
   `.env.example` if it does not already exist. No manual copy step is
   needed.

2. **Configure credentials**: The auto-created `.env` contains placeholder
   values. Replace them with your actual Auth0, MongoDB, Sentry, and other
   service credentials (see [environment variables](#environment-variables)
   section), then rebuild the container:
   * VS Code: Run "Dev Containers: Rebuild Container" from the Command Palette
   * GitHub Codespaces: Run "Codespaces: Rebuild Container" from the Command Palette

   **Tip — skip this step with Codespaces secrets**: Configure your
   credentials as [Codespaces secrets][codespaces-secrets] using the
   same names as the keys in `.env.example`. Codespaces injects them
   as native process environment variables at container start — they
   take precedence over the placeholder values in `.env` without being
   written to disk. No manual editing required.

[codespaces-secrets]: https://docs.github.com/en/codespaces/managing-your-codespaces/managing-secrets-for-your-codespaces

The dev container automatically installs all dependencies including
MongoDB 4.4, Poetry, Python packages, Task, and the Rust compiler.
No manual installation required.

### Manual Setup

If not using dev containers:

* [PyPy3.11](https://www.pypy.org) & pip
* [Task](https://taskfile.dev/)
* MongoDB 4.4.4
* [ggshield](https://docs.gitguardian.com/ggshield-docs/getting-started)
* [Rust compiler](https://www.rust-lang.org/tools/install) (for libcst)

```bash
pip install poetry
poetry install --no-root --with dev
```

### Auth0

An *API* and *Application* have to be setup in Auth0 and the API needs to
have the *Scopes* listed below.

API *Identifier*, Application *Domain* (or the customdomain if one is used),
and Application *Signing Certificate* are needed for the environment variables
(see below). The whole certificate (everything in the field or the downloaded
PEM file) has to be base64 encoded before being added to the environment
variable.

#### Scopes

Corpus:
`write:texts`,
`create:texts`,

Fragmentarium:
`lemmatize:fragments`,
`transliterate:fragments`,
`annotate:fragments`,

Bibliography:
`write:bibliography`,
`admin:bibliography` (trusted internal identity management; never partner M2M),

Dictionary:
`write:words`,
`create:proper_nouns`,

##### Legacy (currently unused) scopes

`access:beta`,
`read:texts`,
`read:fragments`,
`read:bibliography`,
`read:words`,

Folio scopes have the following format:

`read:<Folio name>-folios`

Fragments have additional scopes in the following format:

`read:<Fragment group>-fragments`

#### Access token authorization claims

The backend authorization layer accepts permissions from either claim in the
access token:

* `scope` (space-separated string)
* `permissions` (array of scope strings)

Both sources are merged and unknown values are ignored.

#### Rules / Actions

Rules/Actions that add custom profile fields (for example `eblName`) are still supported.

Rules/Actions that copy permissions into the `scope` claim are no longer
required for backend authorization,
because the backend reads `permissions` directly.

The following legacy Rule examples are kept for reference.

eBL name:

```javascript
function (user, context, callback) {
  const namespace = 'https://ebabylon.org/';
  context.idToken[namespace + 'eblName'] = user.user_metadata.eblName;
  callback(null, user, context);
}
```

Access token scopes (legacy compatibility example):

```javascript
function (user, context, callback) {
  const permissions = user.permissions || [];
  const requestedScopes = context.request.body.scope || context.request.query.scope;
  context.accessToken.scope = requestedScopes
    .split(' ')
    .filter(scope => scope.indexOf(':') < 0)
    .concat(permissions)
    .join(' ');

  callback(null, user, context);
}
```

#### Users

The users should `eblName` property in the `user_metadata`. E.g.:

```json
{
  "eblName": "Surname"
}
```

### Sentry

An organization and project need to be setup in Sentry. *DSN* under
*Client Keys* is needed for the environment variables (see below).

### Environment Variables

The following are needed to run the application:

* [Auth0](https://auth0.com)
* [Sentry](https://sentry.io)
* [Ebl-AI-Api](https://github.com/ElectronicBabylonianLiterature/ebl-ai-api)

See the [Auth0](#auth0) and [Sentry](#sentry) sections below for setup details.

## Secret scanning

This repository blocks commits that introduce detected secrets.

* Local pre-commit scanning is run through GitGuardian ggshield.
* CI also runs GitGuardian in [.github/workflows/secret-scan.yml](.github/workflows/secret-scan.yml).
* In dev containers and Codespaces, ggshield is installed automatically by [.devcontainer/setup.sh](.devcontainer/setup.sh).

Set up local scanning:

```bash
poetry run pre-commit install
ggshield auth login
```

You can also authenticate by exporting `GITGUARDIAN_API_KEY`.

Create a `GITGUARDIAN_API_KEY` for CI and optional local authentication:

1. Sign in to GitGuardian at <https://dashboard.gitguardian.com>.
2. Open your user settings and go to API keys / Personal access tokens.
3. Create a new token with at least scan scope.
4. Copy the token immediately.
5. Add it to your local environment and to the repository GitHub Actions secrets.

Manual commands:

```bash
ggshield secret scan pre-commit
ggshield secret scan path --recursive --use-gitignore .
task test-secrets
```

If a scan fails:

1. Investigate the finding in GitGuardian.
2. Replace real secrets immediately; do not commit them.
3. For test payloads, generate values dynamically instead of storing
   secret-like literals in the repository.

## Development

### Running the tests

```shell script
task format  # Format all files.
task format -- --check  # Check file formatting.
task lint  # Run linter.
task type  # Run type check
task test  # Run tests.  
task test -- -n auto  # Run tests in parallel.
task test -- --cov=ebl --cov-report term --cov-report xml  # Slow in PyPy.
task test-all  # Run format, lint and type checks, and tests.
```

See [pytest-xdist](https://github.com/pytest-dev/pytest-xdist) documentation
for more information on parallel tests. To avoid race condition when running
the tests in parallel run `poetry run python -m ebl.tests.downloader`.

⚠️ Sometimes test results may differ for PyPy and non-PyPy Python (the latter
is used for some automatic checks in this repository). If tests fail with
non-PyPy Python alone, make sure to install and use the same Python version
for debugging.

## Custom Git Shortcut

```shell script
task cp --- commit-message  # Format, lint, git add, commit and push
```

### Codestyle

Use [Black](https://black.readthedocs.io/en/stable/) codestyle and
[PEP8 naming conventions](https://www.python.org/dev/peps/pep-0008/#naming-conventions).
Line length is 88, and bugbear B950 is used instead of E501.
PEP8 checks should be enabled in PyCharm, but E501, E203, and E231 should be
disabled.

Use type hints in new code and add the to old code when making changes.

### Package dependencies

* Avoid directed package dependency cycles.
* Domain packages should depend only on other domain packages.
* Application packages should depend only on application and domain packages.
* Web, infrastructure, etc. should depend only on application and domain packges.
* All packages can depend on common modules in the top-level ebl package.

Dependencies can be analyzed with
[pydepgraph](https://github.com/stefano-maggiolo/pydepgraph):

```shell script
pydepgraph -p . -e tests -g 2 | dot -Tpng -o graph.png
```

### Database

See
[dictionary-parser](https://github.com/ElectronicBabylonianLiterature/dictionary-parser),
[proper-name-importer](https://github.com/ElectronicBabylonianLiterature/proper-name-importer),
[fragmentarium-parser][frag-parser], and
[sign-list-parser](https://github.com/ElectronicBabylonianLiterature/sign-list-parser)
about generating the initial data. There have been chanages to the database
structure since the scripts were initally used and they most likely require
updates to work with latest version of the API.

[frag-parser]: https://github.com/ElectronicBabylonianLiterature/fragmentarium-parser

Use `pull-db.sh` to copy a database to a development MongoDB instance.
It excludes the changelog, selected derived collections, tiles, legacy
photo and folio buckets, owned media binaries and native sign crops by
default. See [media exclusions](#legacy-transition-and-retirement) before
copying private data.

To make the use less tedious the scripts reads defaults from the following
environment varaiables:

```dotenv
PULL_DB_DEFAULT_SOURCE_HOST=<source MongoDB host>
PULL_DB_DEFAULT_SOURCE_USER=<source MongoDB user>
PULL_DB_DEFAULT_SOURCE_PASSWORD=<source MongoDB password>
```

The test use [pymongo_inmemory][pymongo-im] for tests.
Depending on your OS it might be necessary to configure it in order to get the
correct version
of MongoDB. E.g. for Ubuntu add the following environment variables:

[pymongo-im]: https://github.com/kaizendorks/pymongo_inmemory

```dotenv
PYMONGOIM__MONGO_VERSION=4.4
PYMONGOIM__OPERATING_SYSTEM=ubuntu
PYMONGOIM__OS_VERSION=20
```

### Caching

[Falcon-Caching][falcon-caching] middleware can be used for caching.
See the documentation for more information. Configuration is read from
`CACHE_CONFIG` environment variable.

[falcon-caching]: https://falcon-caching.readthedocs.io/

```shell script
CACHE_CONFIG='{"CACHE_TYPE": "simple"}' \
  poetry run waitress-serve --port=8000 --call ebl.app:get_app
```

Falcon-Caching v1.0.1 does not cache `media`. `text` must be used.

```python
@cache.cached(timeout=DEFAULT_TIMEOUT)
def on_get(self, req, resp):
    resp.text = ...
```

`cache-control` decorator can be used to add Cache-Control header to responses.

```python
@cache_control(['public', 'max-age=600'])
def on_get(self, req, resp):
    ...
```

A method to control when the header is added can be passed as the second argument.

```python
@cache_control(['public', 'max-age=600'], lambda req, resp: req.auth is None)
def on_get(self, req, resp):
    ...
```

On a cache hit `cache.cached` returns the stored body without running the
responder or its hooks, so a `cache_control` header is not added to cached
responses. When the header must always be sent, memoize the data instead and
keep the responder uncached:

```python
def __init__(self, repository, cache):
    @cache.memoize(DEFAULT_TIMEOUT)
    def list_ids():
        return repository.list_ids()

    self._list_ids = list_ids

@cache_control(['public', 'max-age=600'])
def on_get(self, req, resp):
    resp.media = self._list_ids()
```

Without further care the two lifetimes add up: a memoized value that is
already `max-age` seconds old is sent with a fresh `max-age`, so a downstream
cache may serve it for almost twice as long. Memoize the computation time with
the data and send it as an `Age` header, as `RealiaListResource` does, so the
total staleness stays within `max-age`.

### Authentication and Authorization

[Auth0](https://auth0.com) and [falcon-auth](https://github.com/vertexcover-io/falcon-auth)
are used for authentication and authorization.

An endpoint can be protected using the `@falcon.before` decorator three ways:

* `@falcon.before(require_scope, "your scope name here")`: Simple check if the
  user is allowed to use the endpoint. Dynamic checks based on the fetched
  data is not possible.
* `@falcon.before(require_folio_scope)`: Dynamically checks if the user can
  read folios based on the folio name from the url
* `@falcon.before(require_fragment_read_scope)`: Dynamically checks if the
  user can read individual fragments by comparing the
`authorized_scopes` from the fragment with the user scopes

For example:

```python
import falcon
from ebl.users.web.require_scope import require_scope, require_fragment_read_scope

@falcon.before(require_fragment_read_scope)
def on_get(self, req, resp):
    ...

@falcon.before(require_scope, "write:texts")
def on_post(self, req, resp):
    ...
```

## Running the application

The application reads the configuration from following environment variables:

 ```dotenv
AUTH0_AUDIENCE=<the Identifier from Auth0 API Settings>
AUTH0_ISSUER=<Domain from Auth Application Settings or custom Branding domain>
AUTH0_PEM=<Signing Certificate (PEM) from Auth0 App, base64 encoded>
MONGODB_URI=<MongoDB connection URI with database>
MONGODB_DB=<MongoDB database. Optional, defaults to authentication database.>
EBL_AI_API=<AI API URL. Use a dummy value if you don't need the AI API.>
SENTRY_DSN=<Sentry DSN>
SENTRY_ENVIRONMENT=<development or production>
CACHE_CONFIG=<Falcon-Caching config. Optional, defaults to Null backend.>
```

Poetry does not support .env-files. The environment variables need to be
configured in the shell, unless ran via [Task](https://taskfile.dev/).
Alternatively an external program can be used to handle the file e.g.
[direnv](https://direnv.net/) or
[Set-PsEnv](https://github.com/rajivharris/Set-PsEnv).

### With Dev Container (Recommended)

If using the dev container, MongoDB is already running locally. Start the application:

```shell script
task start
```

### Locally (Without Dev Container)

```shell script
task start
# or
poetry run waitress-serve --port=8000 --call ebl.app:get_app
```

### Docker image

Build and run the docker image:

```shell script
docker build -t ebl/api .
docker run -p 8000:8000 --rm -it --env-file=FILE --name ebl-api ebl/api
```

If you need to run custom operations inside Docker you can start the shell:

```shell script
docker run --rm -it --env-file=.env --name ebl-shell \
  --mount type=bind,source="$(pwd)",target=/usr/src/ebl ebl/api bash
```

### Docker Compose

Build the images:

```shell script
docker-compose build
```

Run only the API:

```shell script
docker-compose -f ./docker-compose-api-only.yml up
```

Run the full backend including the database and admin interface:

```shell script
docker-compose up
```

⚠️ You must create a script to create the MongoDB user in
`./docker-entrypoint-initdb.d/create-users.js` before the
the database is started for the first time.

```javascript
db.createUser(
  {
    user: "ebl-api",
    pwd: "<password>",
    roles: [
       { role: "readWrite", db: "ebl" }
    ]
  }
)
```

In addition to the variables specified above, the following environment
variables are needed:

```dotenv
MONGODB_URI=mongodb://ebl-api:<password>@mongo:27017/ebl
MONGO_INITDB_ROOT_USERNAME=<Mongo root user>
MONGO_INITDB_ROOT_PASSWORD=<Mongo root user password>
MONGOEXPRESS_LOGIN=<Mongo Express login username>
MONGOEXPRESS_PASSWORD=<Mongo Express login password>
```

#### Local media and Tag Signs

Both Compose configurations pass `MEDIA_API_ENABLED` to the API. Set
`MEDIA_API_ENABLED=true` in the project `.env` and recreate the API container.
Leave legacy photos disabled. For API-only development, point `MONGODB_URI`
at an authenticated replica set with the database name in the URI.

The default bundled MongoDB is standalone. For local transactional writes,
use Docker Compose v2 with the replica set overlay. Set the root credentials
and create the user script described above. Use the same application password
in the following URI. URL-encode special characters in the password.

```dotenv
MEDIA_API_ENABLED=true
MONGODB_URI=mongodb://ebl-api:<password>@mongo:27017/ebl?replicaSet=ebl-dev
```

```sh
docker compose -f docker-compose.yml -f docker-compose-replica.yml up --build
```

This starts a single authenticated development member on its own
`ebl-replica` volume. The health check initializes the set once and waits
for a writable primary before starting the API. The existing standalone
volume is untouched. Load authorized development data into the new volume
and prepare the media indexes before importing photographs. For local
tools outside Compose, use `localhost:27017` with `directConnection=true`
and `replicaSet=ebl-dev`. Use the same two Compose files when stopping
this stack. Keep the volume for subsequent runs.

## Updating data

Changes to the schemas or parsers can lead the data in the database to become obsolete.
Below are instructions how to migrate Fragmentarium and Corpus to the latest state.

### Fragmentarium

Improving the parser can lead to existing transliterations to become obsolete
tokens or invalid. The signs are calculated when a fragment is saved,
but if the sign list is updated the fragments are not automatically updated.

The `ebl.fragmentarium.update_fragments` module can be used to recreate
transliteration and signs in all fragments. A list of invalid fragments is
saved to `invalid_fragments.tsv`.

The script can be run locally:

```shell script
poetry run python -m ebl.fragmentarium.update_fragments
```

, as stand alone container:

```shell script
docker build -t ebl/api .
docker run --rm -it --env-file=.env --name ebl-updater ebl/api \
  poetry run python -m ebl.fragmentarium.update_fragments
```

, or with `docker-compose`:

```shell script
docker-compose -f ./docker-compose-updater.yml up
```

### Corpus

The `ebl.corpus.texts` module can be used to save the texts with the latest schema.
A list of invalid texts is saved to `invalid_texts.tsv`. The script saves the texts
as is. Transliterations are not reparsed.

The script can be run locally:

```shell script
poetry run python -m ebl.corpus.update_texts
```

, as stand alone container:

```shell script
docker build -t ebl/api .
docker run --rm -it --env-file=.env --name ebl-corpus-updater ebl/api \
  poetry run python -m ebl.corpus.update_texts
```

### Alignment

The `ebl.alignment.align_fragmentarium` module can be used to save align all
fragments in the Fragmentarium with the Corpus.
The scripts accepts the following arguments:

```text
-h, --help                     show this help message and exit
-s SKIP, --skip SKIP           Number of fragments to skip.
-l LIMIT, --limit LIMIT        Number of fragments to align.
--minScore MIN_SCORE           Minimum score to show in the results.
--maxLines MAX_LINES           Maximum size of fragment to align.
-o OUTPUT, --output OUTPUT     Filename for saving the results.
-w WORKERS, --workers WORKERS  Number of parallel workers.
-t, --threads                  Use threads instead of processes for workers.
```

The script can be run locally:

```shell script
poetry run python -m ebl.alignment.align_fragmentarium
```

or as stand alone container:

```shell script
docker build -t ebl/api .
docker run --rm -it --env-file=.env --name ebl-corpus-updater ebl/api \
  poetry run python -m ebl.alignment.align_fragmentarium
```

### Media-bound sign annotations

Annotation reads and writes require the media API and `annotate:fragments`
plus read access to both the fragment and the selected photograph. Pass the
photo ID and checksum-backed revision to GET. Compare its `textRevision`
with the fragment GET and echo it with `annotationRevision` on POST.
Treat conflicts as a request to reload and review the binding. Disable
old writers before enabling this version. MongoDB transactions and the
unique partial index on fragment number and media ID are required.
A reading can be linked only once per photograph. Standalone boxes
without a token path can repeat.

For regeneration, call `migrate_cropped_images.regenerate_images` with
the application context, an authenticated curator, an explicit
`AnnotationTarget` and the current set revision. The old bulk deletion
command is disabled. The offline training export supports only verified
public originals up to 40 MP and 128 MiB. Use `-f finished` or `-f selected`
to include the corresponding list in `ebl/fragmentarium/annotations.json`.
Use `-f unfinished` to exclude the finished list. A missing list is an
error. An empty inclusion list or one with no matches exports no sets.
Only nonempty sets in the requested selection undergo binding checks.
An unresolved set in that selection stops the export. Omitting `-f`
includes all nonempty sets.
The same 128 MiB file limit applies to Tag Signs at or below 40 MP.
Larger files in this pixel range can be archived. Migration reports
`Tag Signs unavailable` for these originals, including on dry runs.
Tile preparation is reserved for eligible JPEGs above 40 MP.
Use empty image and annotation directories for each export. A successful
run writes a separate manifest with the media and annotation revisions.
Keep incomplete runs isolated and use fresh directories after any failure.

Regeneration and historical binding stage large sets in batches before
one revision-checked transaction. Reserve private temporary space for the
encoded crops and allow enough transaction capacity for the whole set.
A failed batch leaves the previous revision intact. Interactive saves still
limit changed boxes to 32 million pixels in total and 2.5 million per crop.
Only encoded output overflow may split an interactive job into up to four
smaller batches. All batches must succeed before publishing. Detection
checks proposed boxes against the upright native dimensions. If the
detector or raster workers are busy, retry after the HTTP 503 delay.
Native crops are processed in tile order and returned in annotation order.
New sign crops, training PNGs and generated JPEG previews use sRGB for
supported embedded color profiles. CMYK originals are converted to RGB.
Install Little CMS 2 development headers before building Pillow from source
and run `poetry run python -m scripts.verify_pillow_codecs` to verify support.
Regenerate existing crops to apply the color correction to them.

#### Paging sign images

For the sign overview and cluster endpoints, start with `cursor=start`.
Send each non-null `nextCursor` as the next request's URL-encoded `cursor`
with the same filters. Keys identify a period and cluster in the overview
or a fragment, photo and annotation for individual images. Each request
rechecks visibility and returns up to 64 candidates and 16 MiB of base64
image data. Refresh to see newly added results before the current position.
Older clients may still use `offset=0` and `nextOffset` separately.
Without paging, small results remain arrays. Larger requests fail with
instructions to use paging. The overview with `centroids_only=true` and
`include_unclustered=true` prefers a readable centroid, otherwise it
returns a visible member without changing its `isCentroid` flag.
Crop availability and image reads use the MongoDB primary so replica
lag cannot cause a page to skip a newly published crop.

The annotations repository creates a compound index on sign name,
fragment number and media ID for cursor reads. Individual images stream
in photo order. The overview reads clustered candidates in windows of
256, continuing past hidden or missing members to find a visible fallback.
After a representative is selected, the next window skips its entire cluster.

#### Institutional uploads

Use the matching [data preparation uploader](https://github.com/ElectronicBabylonianLiterature/ebl-api-data-preparation/pull/20)
with this backend checkout. Update the backend first. Displays must be
linked to the stored original's checksum. Include older staged displays
in the migration inventory below. Before validation or upload, provision
the media indexes including `media_file_owner` on `handle.mediaId` and
`deleted`. Use the existing fragments database on a writable replica set.
This command skips legacy bucket indexes.

```sh
poetry run python -m ebl.io.media.backfill prepare-indexes --owned-only \
  --database "$DB" --confirm-database "$DB" --uri-env MONGODB_URI
```

Manifest imports require a single frame and a valid EXIF orientation
for each PHOTO. An absent orientation defaults to upright. An invalid
photo blocks the batch before staging.

On a live upload, the worker commits the original before building native
tiles for eligible JPEGs above 40 MP. Grant the uploader access to
`mediaTiles`, install `djpeg` and provide private temporary storage.
Each worker can require three bytes per pixel of decoder scratch space
plus the source file. Use `--photo-workers 1` to limit parallel work.
Native tile sources are limited to 512 million pixels and 512 MiB.
Native zoom checks ICC segments in the JPEG header before the first scan.
For tagged originals it checks segment completeness, declared profile
length, signature and tag ranges. It requires a three-component source
and an RGB profile that LittleCMS can transform to sRGB. These checks do
not certify every ICC tag or color accuracy. Tiles retain the original
profile. Invalid or incompatible profiles (`InvalidTileProfileError`)
and profiles over 1 MiB (`UnsupportedTileSourceError`) require operator
review and stop automatic retries.
The uploader reports originals beyond these limits as `unsupported`.
Retrying the same source cannot enable zoom. Tile sets whose dimensions
disagree with the original stay hidden until explicit repair.

If the upright JPEG overview exceeds 14 MiB, the builder reduces its
dimensions in steps while keeping JPEG quality and color sampling fixed.
The original and native resolution tiles retain their full dimensions.

For photos without a stored small thumbnail, tile preparation generates
a JPEG with a maximum edge of 240 pixels from the upright overview.
On an existing publication, a verified upload retry or a targeted
`scripts.build_media_tiles` run with `--apply` can restore a missing or
corrupt thumbnail without replacing the native tiles. Review the dry run
first. If a large photo has a stored small thumbnail with missing or
corrupt bytes, run the targeted tile command offline. It verifies the
overview and replaces the damaged handle only if the stored representations
still match. A replacement needs the media indexes, a writable replica set
and permission to write owned representations. Check existing upload
receipts against the new handle before retrying an upload.

Search rows preserve the selected primary. If it has no small
thumbnail, the API can return `mediaSummary.thumbnailMediaId` and
`mediaSummary.thumbnail` for the first readable photo with a small preview.

A pending tile result preserves the upload and allows a verified retry
using the same receipt. Automatic retries verify published generations
and leave incomplete or corrupt sets for review. If a pending result
persists, confirm no worker is using that photo before the targeted
repair in step 3 below. Use the media ID in the receipt's `stored._id`.
Keep reconciliation and manual maintenance separate from active uploads.
Repeat the upload after repair to update the receipt.

#### Prepare owned photographs before enabling Tag Signs

1. Rehearse on an isolated replica set with a recoverable snapshot of the
   media registry, original and derived files, fragments, annotation sets
   and history. Stop older annotation writers and crop jobs. They address
   whole fragments and can overwrite photo-specific data. Keep writes
   paused through the cutover. Check for duplicate bindings before creating
   the unique partial index.
2. Use a matching checkout and locked Poetry environment on Linux. The API
   runtime image omits the offline tools. Set `MONGODB_URI` through the usual
   secret mechanism, including the database name. Verify the media indexes
   and write lock initialized by the media repository. Set `DB` to that exact
   database name and `ID` to a reviewed active PHOTO identifier. Run a dry
   check, review the result and capacity, then apply one ID at a time.

   ```sh
   poetry run python -m scripts.migrate_media_originals \
     --database "$DB" --media-id "$ID"
   poetry run python -m scripts.migrate_media_originals \
     --database "$DB" --media-id "$ID" --apply
   ```

   Use `--all-photos` instead of `--media-id` for an inventory. Record the
   per-ID results and exit status. Missing bytes require archival recovery.
   For one borrowed original, add `--source-file PATH` to both commands to
   verify and use an independently recovered exact file. Never synthesize
   an original from a preview. The command checks the original and reads
   back staged bytes before switching references. It preserves previous
   files. For photos up to 40 MP, rerun this step to repair missing or
   corrupt small thumbnails, even for already owned originals. It creates
   an upright JPEG up to 240 pixels per side and preserves other sizes.
   If a replaced thumbnail was recorded in an upload receipt, reconcile
   the receipt against the active media before retrying that upload.
   Rerun after interruption or an uncertain transaction result.
   Inspect active handles and staged records before any separate cleanup.
3. Use a supported libjpeg-turbo `djpeg` and private scratch space for JPEGs
   over 40 MP. Repair older sets without an integrity manifest. Review
   the dry run before adding `--apply`.

   ```sh
   poetry run python -m scripts.build_media_tiles \
     --database "$DB" --media-id "$ID"
   poetry run python -m scripts.build_media_tiles \
     --database "$DB" --media-id "$ID" --apply
   ```

4. Start the new API with `MEDIA_API_ENABLED=true`. Check authenticated
   lists, `original.annotationReady`, exact original bytes, upright previews,
   native detail and permission denials. Verify detector PNG compatibility
   and subprocess CPU, address space and temporary disk limits on the
   deployment runtime. Review historical sets as described below. Deploy
   the matching frontend before admitting edits.
5. Rehearse with access to legacy buckets denied. Save and reopen a box,
   compare its crop with the upright original, and confirm a stale writer
   receives a conflict. For rollback, freeze writes and retain the new
   data and binaries. Never resume fragment-wide writes over bound sets.
   If any media have restricted scopes, keep legacy photo and thumbnail
   routes disabled or deny access to those files in legacy storage before
   rolling back the media API. Older deployments only check fragment access.
   Keep archival originals and unresolved records protected. Retiring other
   consumers of legacy storage requires a separate inventory.

#### Review a historical annotation set

1. Preserve an immutable snapshot of the exact BSON document and its prior
   crops. Independently establish the typed original file ID and SHA-256
   from a trusted archival record tied to this annotation set. A matching
   filename, single photo, dimensions or primary flag cannot establish this.
2. Compare **every** box and every token path with the archived evidence,
   authorized original and current text. Confirm upright full-frame
   percentages without transformations. Leave any ambiguity unresolved,
   including missing originals, multiple candidate sets or missing evidence.
   In particular, keep all 181 VAT.269 boxes blocked until individually reviewed.
3. In a trusted offline curator process, construct `HistoricalReview` from
   the archive reference, typed file ID, original digest, SHA-256 of the
   original BSON including its ID, SHA-256 of the reviewed UTF-8 ATF, exact
   reviewed count and `upright-percent-v1`. Record the reviewer and immutable
   evidence outside the application. This is a trusted attestation, never
   supplied by a web client or inferred from the current gallery.
   If multiple boxes reference one token, supply only independently
   verified corrections in `HistoricalReview.path_corrections`. For example,
   `PathCorrection("box-17", (0, 0, 0), (0, 0, 2), "nu", "NU")` identifies
   the box, archived duplicate path, reviewed path, value and sign name.
   The default `kind` is `HasSign`. The service checks the new reading
   against the text, preserves IDs and geometry, and records the correction
   with the archive digest. Leave the set blocked if the evidence cannot
   establish a unique reading for every linked box.
4. Call `context.get_annotations_service().bind_reviewed(target, user, review)`
   for that single binding. The service validates provenance and versions,
   regenerates all crops, and publishes the audited binding atomically.
   Verify the result and changelog before resuming editing. Keep the old
   crops and archive. On failure or an uncertain result re-read first.
   Sets exceeding the box count or individual crop limit require separate review.
   An archived empty set may be verified with a count of zero under the same
   evidence requirements. This allows other photographs to be annotated.

#### Review paths after a transliteration change

Keep the editor closed until a curator compares the archived annotation
set against the current edition. Verify each updated path and reading.
In the trusted offline process, construct `TextReview` with the archive
reference, current annotation revision, previous text digest from the set
and reviewed text digest from the fragment. Call
`service.review_edition(target, user, review, entries)` with the original
photo binding and the complete reviewed list of boxes. This preserves
unchanged crops and records the review alongside the new revision. Repeat
the review if either the edition or annotation set changes before publication.

### Steps to update the production database

1) Implement the new functionality.
2) Implement fallback to handle old data, if the new model is incompatible.
3) Test that fragments are updated correctly in the development database.
4) Deploy to production.
5) Run the migration script. Do not start the script until the deployment
   has been succesfully completed.
6) Fix invalid fragments.
7) Remove fallback logic.
8) Deploy to production.

### Importing .atf files

Importing and conversion of external .atf files which are encoded according
to the oracc and c-ATF standards to the eBL-ATF standard.

* For a description of eBL-ATF see: [eBL-ATF specification](https://github.com/ElectronicBabylonianLiterature/ebl-api/blob/master/docs/ebl-atf.md)
* For a list of differences between the ATF flavors see: [eBL ATF and other
  ATF flavors][atf-flavors]

[atf-flavors]: https://github.com/ElectronicBabylonianLiterature/generic-documentation/wiki/eBL-ATF-and-other-ATF-flavors

To run use:
<!-- usage -->
```sh-session
poetry run python -m ebl.atf_importer.application.atf_importer \
  [-h] -i INPUT -g GLOSSARIES_DIRECTORY -l LOGDIR [-a] [-s]

```
<!-- usagestop -->
#### Command line options

* `-h` shows help message and exits the script.
* `-i` INPUT, `--input` INPUT : Path of the input directory (`required`).
* `-l` LOGDIR, `--logdir` LOGDIR : Path of the log files directory (`required`).
* `-g` GLODIR, `--glodir` GLODIR : Path to the glossaries (`.glo` files)
  directory (`required`).
* `-a` AUTHOR, `--author` AUTHOR : Name of the author of the imported
  fragments. If not specified a name needs to be entered manually for every
  fragment (`optional`).

* The importer always tries to import all `.atf` files from one given input
  `-i` folder. To every imported folder a path to a folder with glossary
  file(s) (`.glo`) must be specified via `-g`. You can also assign an author
  to all imported fragments which are processed in one run via the `-a`
  option. If `-a` is omitted the atf-importer will ask for an author for
  each imported fragment.

Example calls:

```sh-session
poetry run python -m ebl.atf_importer.application.atf_importer \
  -i "ebl/atf_importer/data/input/" \
  -l "ebl/atf_importer/data/logs/" \
  -g "ebl/atf_importer/data/glossary" \
  -a "atf_importer"
poetry run python -m ebl.atf_importer.application.atf_importer \
  -i "ebl/atf_importer/data/input_cdli_atf/" \
  -l "ebl/atf_importer/data/logs/" \
  -g "ebl/atf_importer/data/glossary" \
  -a "test"
poetry run python -m ebl.atf_importer.application.atf_importer \
  -i "ebl/atf_importer/data/input_c_atf/" \
  -l "ebl/atf_importer/data/logs/" \
  -g "ebl/atf_importer/data/glossary" \
  -a "test"
```

#### Troubleshooting

If a fragment cannot be imported check the console output for errors. Also
check the specified log folder (`error_lines.txt`,
`unparsable_lines_[fragment_file].txt`, `not_imported_files.txt`) and see
which lines could not be parsed.
If lines are faulty, fix them manually and retry the import process. If
tokes are not lemmatized correctly, check the log-file
`lemmatization_log.txt`.

## Acknowledgements

CSL-JSON schema is based on
[citation-style-language/schema](https://github.com/citation-style-language/schema)
Copyright (c) 2007-2018 Citation Style Language and contributors.
Licensed under MIT License.

### Legacy transition and retirement

Use `MEDIA_API_ENABLED=true` and build the frontend with
`REACT_APP_MEDIA_GALLERY_ENABLED=true`. Keep `LEGACY_PHOTOS_ENABLED=false`
(the default). Remove any old override and restart the API. Legacy photo
and thumbnail endpoints return 404. Fragment search and the gallery use
authorized media. The interesting-fragment sample uses active, public
PHOTO associations. Check owned originals, displays, thumbnail coverage,
bulk export and native zoom before release. Missing media will no longer
be replaced by a file from a legacy bucket. The API refuses to start
with legacy routes enabled and the media API disabled because the media
service enforces item permissions and archived restrictions on both routes.

Preserve archived originals and `mediaLegacyBlocks` during migration and
recovery. Detaching, replacing or deleting a restricted photograph can
leave a filename that no longer identifies its original permission scope.
Keep access to legacy buckets denied even during rollback. Deployments
predating the switch require an independent proxy or storage block.

Development database pulls omit owned GridFS files and chunks, native
sign crops, legacy photos, thumbnails, folios and tile data. Use a fresh
private dump folder and an isolated target. Existing local files and
collections remain in place. Set `PULL_DB_INCLUDE_MEDIA=true` only for
authorized copies that need the owned media bucket and sign crops.
Legacy photos, thumbnails, folios and tile data stay excluded even with this option.
