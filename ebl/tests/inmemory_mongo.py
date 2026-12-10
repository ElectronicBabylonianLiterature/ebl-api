import os

from pymongo import MongoClient

# CI runs the tests against mongo:7.0 (.github/workflows/main.yml). The local
# in-memory server uses the same version, whatever PYMONGOIM__MONGO_VERSION
# the shell sets, so that a test behaves the same locally and in CI.
MONGO_VERSION = "7.0"

# MongoDB 7.0 has no ephemeralForTest engine and caches up to half the
# machine's memory in WiredTiger; the tests need a fraction of that.
CACHE_SIZE = "256M"


def configure_inmemory_mongo() -> None:
    os.environ["PYMONGOIM__MONGO_VERSION"] = MONGO_VERSION
    os.environ.setdefault("PYMONGOIM__OPERATING_SYSTEM", "ubuntu")
    os.environ.setdefault("PYMONGOIM__OS_VERSION", "20")


def limit_cache(client: MongoClient) -> None:
    client.admin.command(
        "setParameter",
        1,
        wiredTigerEngineRuntimeConfig=f"cache_size={CACHE_SIZE}",
    )
