# Large photo previews and native zoom

The gallery detects completed image sets automatically. Deploy the API and
frontend in either order. The API continues to use existing displays until
the offline command publishes a complete set. There is no request-time
decoding, automatic database migration or change to original files.

## Prepare a batch

Run from a checkout of the deployed backend revision with its locked
Poetry dependencies and supported libjpeg-turbo `djpeg` on PATH. The API
runtime image omits this offline command. Verify the environment with
`poetry run python -m scripts.build_media_tiles --help` and `djpeg -version`.
Stop older development workers and update any pre-release tile readers
before applying a batch. Select the intended database in `MONGODB_URI`
through the usual credential mechanism. Use a private directory with room
for the input and three temporary bytes per pixel of raster data.
For AO.5377 the scratch space requirement is approximately 405 MB.

```sh
poetry run python -m scripts.build_media_tiles --database ebldev --media-id 97cbcae6-adb0-5ceb-b8cd-c59d343c36f6
```

The example requires that the selected database contains this media ID.
Repeat `--media-id` for several images or use `--all-large` for every active
JPEG photo over 40 MP. The default dry run reads and decodes each eligible
original and reports the encoded byte count. Check available storage first.
The payload excludes MongoDB overhead, replication and backup costs.

Add `--apply` to publish the same selection. Use the same command after new
uploads. All explicit IDs are checked for valid syntax before any write.
On retry the worker checks the overview and expected tile keys before
skipping a set. This reads cache records, so prefer a targeted retry.
Each build reserves a new generation. Only that generation can publish
its manifest once every image exists. Avoid running overlapping batches
for the same ID. A superseded worker exits with a failure. No original,
upload receipt, legacy file, or stored display is replaced. The command needs
read access to the underlying media and write access to the cache on apply.

## Recover after interruption

Rerun the same selection to regenerate incomplete sets for active photos.
After a failed deletion or worker interruption, inspect abandoned data with
`poetry run python -m scripts.build_media_tiles --database ebldev --reconcile`.
Use the intended database name. The scan streams cache keys, checks the
active original and skips its current generation, including work in progress.
Repeat with `--apply` to remove only abandoned generations. Run again after
workers stop to catch any late writes. Verify the next dry run reports zero.
Schedule this check after batches and whenever cleanup warnings appear.

Development database copies exclude `mediaTiles`. Regenerate locally from
authorized originals when needed. Existing dump folders may contain older
copies and must be handled under the same access controls as photos.

## Verify

For an authorized fragment, the corresponding entry in `GET /media?fragment=…`
will have a display and a `representations.tiles` object. The display is an
oriented JPEG of at most 5,120 pixels on its longest edge. The gallery fetches
only visible PNG tiles via
`GET /media/{id}/tiles/{divisor}/{x}/{y}?fragment=…`.
Coordinates start at zero. Divisor 1 contains the native decoded pixels.
Coarser levels use powers of two up to the advertised maximum. Each request
checks fragment access, the current media association and per-photo read
scopes before returning image data. For tiled photos pass the opaque
`representations.tiles.revision` as the optional `revision` query parameter
on display, tile and original requests. On HTTP 409, refresh the listing
and replace the preview and tiles together. Unversioned URLs still work.
The cache
is keyed by media ID and original SHA-256. The worker rechecks the active
original before and after publication. Deleting the original invalidates
the set and removes its derived files. If cache cleanup fails, the server
logs the media ID for follow-up and completes the original deletion.
Listing and display requests fall back to the stored representations if
the cache is unavailable.

Review skipped or failed originals individually. The generator requires
a recorded SHA-256 and a single JPEG frame, limits input to 512 MiB and 512 MP,
and applies the decoder's 256 MB memory setting and 100-scan limit.
Temporary rasters are processed in strips. Existing previews and downloads
remain available if the generator cannot process a photo.
