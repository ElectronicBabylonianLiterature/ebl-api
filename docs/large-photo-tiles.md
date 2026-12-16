# Large photo previews and native zoom

The gallery detects completed image sets automatically. Deploy the API and
frontend in either order. The API continues to use existing displays until
the offline command publishes a complete set. There is no request-time
decoding, automatic database migration or change to original files.

## Prepare a batch

Use the backend environment with the supported libjpeg-turbo `djpeg` on
PATH. Select the intended database in `MONGODB_URI` through the usual
credential mechanism. Use a private local temporary directory with room
for a copy of the input plus three bytes per pixel of temporary raster data.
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
uploads. Completed sets are skipped. A failed job exits nonzero and can be
rerun. A lost connection can leave unpublished records in `mediaTiles`.
Rerunning writes the same keys and publishes the manifest last. No original,
upload receipt, legacy file, or stored display is replaced. The command needs
read access to the underlying media and write access to the cache on apply.

## Verify

For an authorized fragment, the corresponding entry in `GET /media?fragment=…`
will have a display and a `representations.tiles` object. The display is an
oriented JPEG of at most 5,120 pixels on its longest edge. The gallery fetches
only visible PNG tiles via
`GET /media/{id}/tiles/{divisor}/{x}/{y}?fragment=…`.
Coordinates start at zero. Divisor 1 contains the native decoded pixels.
Coarser levels use powers of two up to the advertised maximum. Each request
checks fragment access, the current media association and per-photo read
scopes before returning image data. The cache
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
