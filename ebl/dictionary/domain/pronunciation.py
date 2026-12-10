"""Pronunciation audio of dictionary words.

The audio is rendered in advance, outside the API, by the batch scripts in
ebl-api-data-preparation (dictionary-update/pronunciation: render.py renders
the IPA that the frontend computes for each lemma with Azure Speech, upload.py
stores it). It is kept in the GridFS bucket "pronunciations", one file per
word, with the metadata {wordId, key, ipa, engine}. The API only serves it,
and deletes it when a word's lemma changes, until the next batch run.
"""

import hashlib

PRONUNCIATION_CONTENT_TYPE = "audio/mpeg"

# The engine of the stored audio. Audio of another engine is not served.
PRONUNCIATION_ENGINE = "azure de-DE-FlorianMultilingualNeural -15% 16k32k"


def pronunciation_key(engine: str, ipa: str) -> str:
    return hashlib.sha256(f"{engine}\n{ipa}".encode()).hexdigest()
