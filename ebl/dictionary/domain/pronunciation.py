import hashlib

PRONUNCIATION_CONTENT_TYPE = "audio/mpeg"

PRONUNCIATION_ENGINE = "azure de-DE-FlorianMultilingualNeural -15% 16k32k"


def pronunciation_key(engine: str, ipa: str) -> str:
    return hashlib.sha256(f"{engine}\n{ipa}".encode()).hexdigest()
