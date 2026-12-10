# Photo migration credit encoding

By default, the legacy photo migration preserves the Latin-1 text returned by
Pillow for EXIF Artist and Copyright fields. Some eBL writers stored UTF-8 bytes
in these fields. For a batch known to use that convention, generate a new plan
with `dry-run --exif-credit-encoding utf-8`. That mode uses strict UTF-8 when
possible and preserves the original text if decoding fails. The EXIF fields
carry no reliable encoding marker. For sources of unknown encoding, retain the
default `latin-1` mode so a valid Latin-1 credit cannot be reinterpreted.

Apply uses the encoding recorded by the plan. A legacy schema 2 plan with no
encoding field uses Latin-1, which matches how its photo credits were originally
read. Its source snapshot and file checksum still have to match. Existing
Latin-1 dry-run and apply reports can resume with their original options. To
use UTF-8 for an earlier plan's sources, generate a fresh plan and use a new
apply report path. Plan generation and application do not modify the source
image bytes. Updating already imported credits requires metadata reconciliation.
