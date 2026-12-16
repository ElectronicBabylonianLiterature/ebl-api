"""Optional, per-repository search snapshots for primary replica-set reads."""

import logging
import os
from threading import Lock, Thread
from contextlib import suppress
from time import monotonic, sleep
from typing import Callable

from pymongo import ReadPreference
from pymongo.change_stream import CollectionChangeStream
from pymongo.collection import Collection
from pymongo.errors import PyMongoError
from pymongo.read_concern import ReadConcern

from ebl.common.query.position_index import PositionIndex

logger = logging.getLogger(__name__)


class SearchSnapshot:
    def __init__(
        self, source: Collection, build: Callable[[Collection], PositionIndex]
    ):
        self._source = source
        self._build = build
        self._enabled = os.getenv("EBL_SEARCH_SNAPSHOTS") == "1"
        self._lock = Lock()
        self._building = False
        self._retry_after = 0.0
        self._identity: tuple | None = None
        self._changes: CollectionChangeStream | None = None
        self._index: PositionIndex | None = None

    def _primary(self) -> tuple | None:
        if self._source.read_preference != ReadPreference.PRIMARY:
            return None
        hello = self._source.database.command("hello")
        if not hello.get("isWritablePrimary") or not hello.get("setName"):
            return None
        identity = hello["topologyVersion"]["processId"], hello["electionId"]
        # Wait for the write observed at entry, even if unrelated collections
        # keep advancing the replica's latest timestamp. Never chase a moving
        # target or consult a stream before that write is majority visible.
        target = hello["lastWrite"]["opTime"]["ts"]
        deadline = monotonic() + 0.1
        while hello["lastWrite"]["majorityOpTime"]["ts"] < target:
            if monotonic() >= deadline:
                return None
            sleep(0.005)
            hello = self._source.database.command("hello")
            if (
                not hello.get("isWritablePrimary")
                or (hello["topologyVersion"]["processId"], hello["electionId"])
                != identity
            ):
                return None
        return identity

    def _current(self) -> bool:
        # Watch the whole source, including edits that change only permissions
        # or line structure. A replica transition invalidates the entire build.
        return (
            self._changes is not None
            and self._identity is not None
            and self._primary() == self._identity
            and self._changes.try_next() is None
            and self._changes.alive
        )

    def _discard(self) -> None:
        self._index = None
        changes, self._changes = self._changes, None
        if changes is not None:
            with suppress(PyMongoError):
                changes.close()

    def _warm(self) -> None:
        try:
            self._identity = self._primary()
            if self._identity is None:
                return
            source = self._source.with_options(read_concern=ReadConcern("majority"))
            self._changes = source.watch(max_await_time_ms=1)
            # Include writes immediately before the stream opened in our scan.
            if self._primary() != self._identity:
                return
            index = self._build(source)
            with self._lock:
                if self._current():
                    self._index = index
                    logger.info("Prepared positional index for %s", source.name)
        except (PyMongoError, KeyError, TypeError, ValueError):
            logger.warning(
                "Cannot prepare %s search snapshot", self._source.name, exc_info=True
            )
        finally:
            with self._lock:
                self._building = False
                if self._index is None:
                    self._retry_after = monotonic() + 30
                    self._discard()

    def current(self) -> PositionIndex | None:
        if not self._enabled:
            return None
        with self._lock:
            if self._building or monotonic() < self._retry_after:
                return None
            if self._index is not None:
                try:
                    if self._current():
                        return self._index
                except (PyMongoError, KeyError):
                    logger.warning("Search snapshot validation failed", exc_info=True)
                self._discard()
            self._building = True
            Thread(target=self._warm, daemon=True).start()
            return None
