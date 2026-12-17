"""Optional, per-repository search snapshots for primary replica-set reads."""

import logging
import os
from threading import Condition, Lock, Thread
from contextlib import suppress
from time import monotonic, monotonic_ns, sleep
from typing import Callable

from pymongo import ReadPreference
from pymongo.change_stream import CollectionChangeStream
from pymongo.collection import Collection
from pymongo.errors import PyMongoError
from pymongo.read_concern import ReadConcern

from ebl.common.query.position_index import PositionIndex

logger = logging.getLogger(__name__)
MAJORITY_WAIT_SECONDS = 0.1


class SearchSnapshot:
    def __init__(
        self,
        source: Collection,
        build: Callable[..., PositionIndex],
        *,
        indexed_fields: frozenset[str] | None = None,
        editable_fields: frozenset[str] = frozenset(),
        insertion_order: Callable[[Collection], dict[object, tuple]] | None = None,
    ):
        self._source = source
        self._indexed_fields = indexed_fields
        self._editable_fields = editable_fields
        self._insertion_order = insertion_order
        self._checked_since = 0
        self._build = build
        self._enabled = os.getenv("EBL_SEARCH_SNAPSHOTS") == "1"
        self._lock = Lock()
        self._ready = Condition(self._lock)
        self._checking = False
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
        deadline = monotonic() + MAJORITY_WAIT_SECONDS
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

    def _validate(self, index: PositionIndex) -> PositionIndex | None:
        # Coalesce events by ID and read the final majority-visible state.
        # Never publish an insert directly from a change event: the document
        # may already have been deleted, restricted or reinserted.
        changes, indexed_fields = self._changes, self._indexed_fields
        if changes is None or self._identity is None:
            return None
        for _ in range(3):
            if self._primary() != self._identity:
                return None
            keys = set()
            inserted = False
            for _ in range(64):
                event = changes.try_next()
                if not changes.alive:
                    return None
                if event is None:
                    break
                kind = event["operationType"]
                if indexed_fields is None:
                    return None
                if kind in ("insert", "delete"):
                    inserted |= kind == "insert"
                    keys.add(event["documentKey"]["_id"])
                    continue
                if kind != "update":
                    return None
                diff = event["updateDescription"]
                paths = [
                    *diff["updatedFields"],
                    *diff["removedFields"],
                    *(entry["field"] for entry in diff.get("truncatedArrays", [])),
                ]
                if not paths or diff.get("disambiguatedPaths"):
                    return None
                fields = {path.split(".", 1)[0] for path in paths} & indexed_fields
                if fields - self._editable_fields:
                    return None
                if fields:
                    keys.add(event["documentKey"]["_id"])
            else:
                return None
            if not keys:
                return index
            if len(keys) > 16:
                return None
            source = self._source.with_options(read_concern=ReadConcern("majority"))
            patch = self._build(source, keys=list(keys))
            reorder = self._insertion_order
            order = reorder(source) if inserted and reorder is not None else None
            updated = index.updated(patch, keys, order=order)
            if updated is None:
                return None
            index = updated
            # Recheck the stream after fetching the changed rows.
        return None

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
            validated = self._validate(index)
            if validated is not None:
                with self._lock:
                    self._index = validated
                logger.info("Prepared positional index for %s", source.name)
        except (PyMongoError, KeyError, TypeError, ValueError, AttributeError):
            logger.warning(
                "Cannot prepare %s search snapshot", self._source.name, exc_info=True
            )
        finally:
            with self._lock:
                self._building = False
                if self._index is None:
                    self._retry_after = monotonic() + 30
                    self._discard()

    def _check_exclusively(self, index: PositionIndex) -> PositionIndex | None:
        # Called with the state lock held. Let other readers register while
        # one thread owns the cursor. Only share a check that began after
        # the caller arrived, even when another check has since started.
        self._checking = True
        self._lock.release()
        try:
            return self._validate(index)
        finally:
            self._lock.acquire()
            self._checking = False
            self._ready.notify_all()

    def current(self) -> PositionIndex | None:
        if not self._enabled:
            return None
        requested = monotonic_ns()
        if not self._lock.acquire(timeout=0.01):
            logger.debug("Search validation busy for %s", self._source.name)
            return None
        try:
            if self._checking and not self._ready.wait_for(
                lambda: not self._checking or requested < self._checked_since,
                timeout=0.1,
            ):
                return None
            if self._building or monotonic() < self._retry_after:
                return None
            index = self._index
            if index is not None:
                if requested < self._checked_since:
                    return index
                try:
                    started = monotonic_ns()
                    validated = self._check_exclusively(index)
                    if validated is not None:
                        self._checked_since = started
                        self._index = validated
                        return validated
                except (PyMongoError, KeyError, TypeError, ValueError, AttributeError):
                    logger.warning("Search snapshot validation failed", exc_info=True)
                self._discard()
            self._building = True
            try:
                Thread(target=self._warm, daemon=True).start()
            except RuntimeError:
                self._building = False
                self._retry_after = monotonic() + 30
                logger.warning("Cannot start search index builder", exc_info=True)
            return None
        finally:
            self._lock.release()
