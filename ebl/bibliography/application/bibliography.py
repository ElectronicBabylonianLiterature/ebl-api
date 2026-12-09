import logging
from typing import Any, Dict, Iterable, Mapping, Optional, Sequence

import attr
from pydash import uniq_with

from ebl.bibliography.application.duplicate_detection import (
    BibliographyDuplicateDetector,
)
from ebl.bibliography.application.bibliography_repository import (
    BibliographyRepository,
    BibliographyUpdateConflictError,
)
from ebl.bibliography.application.bibliography_identity import (
    BibliographyIdentityContext,
    create_with_identity_claims,
    update_with_identity_claims,
)
from ebl.bibliography.application.partner_bibliography import PartnerBibliography
from ebl.bibliography.application.reference_search import find_bibliography_entry
from ebl.bibliography.application.redirect_resolution import (
    follow_bibliography_redirect,
)
from ebl.bibliography.application.search_queries import (
    parse_author_year_and_title,
    parse_container_title_short_and_collection_number,
    parse_title_short_and_volume,
)
from ebl.bibliography.application.server_owned_fields import (
    changed_server_owned_fields,
    preserve_persisted_fields,
    reject_submitted_server_owned_fields,
    reject_unknown_metadata_fields,
)
from ebl.bibliography.application.update_target import stored_entry_for_update
from ebl.bibliography.domain.reference import BibliographyId, Reference
from ebl.changelog import Changelog
from ebl.errors import DataError, DuplicateError, NotFoundError
from ebl.users.domain.user import User

logger = logging.getLogger(__name__)


class Bibliography:
    def __init__(self, repository: BibliographyRepository, changelog: Changelog):
        self._repository = repository
        self._changelog = changelog
        self._partner = PartnerBibliography(self, repository)
        self._identity = BibliographyIdentityContext(repository, changelog)

    def create(self, entry: dict, user: User) -> str:
        return create_with_identity_claims(self._identity, entry, user)

    def create_metadata(self, entry: dict, user: User) -> str:
        reject_submitted_server_owned_fields(entry)
        return self.create(entry, user)

    def find(self, id_: str):
        return find_bibliography_entry(id_, self._repository)

    def find_documents(self, ids: Iterable[str]) -> Dict[str, dict]:
        """Resolve each ID exactly like `find`, in one query for plain IDs.

        IDs that are not stored IDs of current entries (citation keys,
        aliases, deprecated entries) fall back to `find`, which raises the
        same errors.
        """
        unique_ids = list(dict.fromkeys(ids))
        if not unique_ids:
            return {}
        current = {
            entry["id"]: entry
            for entry in self._repository.query_by_ids(unique_ids)
            if not entry.get("deprecated", False)
        }
        return {id_: current.get(id_) or self.find(id_) for id_ in unique_ids}

    def find_many(self, ids: Sequence[str]):
        resolved_entries: list[dict] = []
        seen_ids: set[str] = set()
        for entry in self._repository.query_by_ids(ids):
            try:
                resolved_entry = self._follow_redirect(entry)
            except (NotFoundError, DuplicateError) as error:
                logger.warning(
                    "Skipping unresolvable bibliography entry %s: %s",
                    entry["id"],
                    error,
                )
                continue
            resolved_id = resolved_entry["id"]
            if resolved_id not in seen_ids:
                resolved_entries.append(resolved_entry)
                seen_ids.add(resolved_id)
        return resolved_entries

    def _follow_redirect(self, entry: dict) -> dict:
        return follow_bibliography_redirect(entry, self._repository.query_by_id)

    def update_metadata(self, entry: dict, user: User) -> None:
        """Edit the metadata of an entry, keeping its persisted identity state.

        The only way to write an existing entry, for clients and for trusted
        internal callers alike. Client-editable CSL fields are replaced by the
        submission; `aliases`, `citationKey`, `deprecated`, `redirectTo` and
        every other persisted field the client does not own are carried over
        from the stored record.

        A submitted server-owned field that disagrees with stored state is a
        conflict: never a silent overwrite, and never a silent drop either, so a
        caller holding a stale identity is told to reload rather than writing on
        top of the newer state.
        """
        stored_entry = stored_entry_for_update(
            entry, self._repository.query_by_id, self.find
        )
        reject_unknown_metadata_fields(entry, stored_entry)
        self._reject_changed_server_owned_fields(entry, stored_entry)
        update_with_identity_claims(
            self._identity,
            preserve_persisted_fields(entry, stored_entry),
            user,
            stored_entry,
        )

    @staticmethod
    def _reject_changed_server_owned_fields(entry: dict, stored_entry: dict) -> None:
        if changed_fields := changed_server_owned_fields(entry, stored_entry):
            raise BibliographyUpdateConflictError(stored_entry["id"], changed_fields)

    def _identifier_matches(self, query: str) -> Sequence[dict]:
        identifier = query.strip()
        if not identifier:
            return []
        try:
            return [self.find(identifier)]
        except (NotFoundError, DuplicateError):
            return []

    def search(self, query: str) -> Sequence[dict]:
        identifier_result = self._identifier_matches(query)

        author_query_result: Sequence[dict] = []
        author_query = parse_author_year_and_title(query)
        if any(value is not None for value in author_query.values()):
            author_query_result = self.search_author_year_and_title(
                author_query["author"], author_query["year"], author_query["title"]
            )

        container_query_result: Sequence[dict] = []
        container_query = parse_container_title_short_and_collection_number(query)
        if any(value is not None for value in list(container_query.values())):
            container_query_result = self.search_container_title_and_collection_number(
                container_query["container_title_short"],
                container_query["collection_number"],
            )

        title_short_volume_result: Sequence[dict] = []
        title_short_volume_query = parse_title_short_and_volume(query)
        if any(value is not None for value in list(title_short_volume_query.values())):
            title_short_volume_result = self.search_title_short_and_volume(
                title_short_volume_query["title_short"],
                title_short_volume_query["volume"],
            )
        results = uniq_with(
            [
                *identifier_result,
                *author_query_result,
                *container_query_result,
                *title_short_volume_result,
            ],
            lambda a, b: a["id"] == b["id"],
        )
        return [entry for entry in results if not entry.get("deprecated", False)]

    def list_all_bibliography(self) -> Sequence[str]:
        return self._repository.list_all_bibliography()

    def find_duplicate_candidates(self, entry: dict, limit: int = 10) -> dict:
        return (
            BibliographyDuplicateDetector(self._repository)
            .find_candidates(entry, limit)
            .to_dict()
        )

    def create_partner_entry(self, entry: dict, user: User) -> Optional[dict]:
        return self._partner.create_entry(entry, user)

    def create_partner_entry_with_duplicate_override(
        self, entry: dict, override: Mapping[str, Any], user: User
    ) -> None:
        self._partner.create_entry_with_duplicate_override(entry, override, user)

    def update_partner_entry(self, id_: str, entry: dict, user: User) -> Optional[dict]:
        return self._partner.update_entry(id_, entry, user)

    def export_page(self, cursor: Optional[str] = None, limit: int = 50) -> dict:
        return self._partner.export_page(cursor, limit)

    def find_partner_entry(self, id_: str) -> dict:
        return self._partner.find_entry(id_)

    def search_author_year_and_title(
        self,
        author: Optional[str] = None,
        year: Optional[int] = None,
        title: Optional[str] = None,
    ) -> Sequence[dict]:
        return self._repository.query_by_author_year_and_title(author, year, title)

    def search_container_title_and_collection_number(
        self,
        container_title: Optional[str] = None,
        collection_number: Optional[str] = None,
    ) -> Sequence[dict]:
        return self._repository.query_by_container_title_and_collection_number(
            container_title, collection_number
        )

    def search_title_short_and_volume(
        self,
        title_short: Optional[str] = None,
        volume: Optional[str] = None,
    ) -> Sequence[dict]:
        return self._repository.query_by_title_short_and_volume(title_short, volume)

    def canonicalize_references(
        self, references: Sequence[Reference]
    ) -> tuple[Reference, ...]:
        canonical_references: list[Reference] = []
        invalid_references: list[str] = []

        for reference in references:
            try:
                entry = self.find(reference.id)
            except (NotFoundError, DuplicateError):
                invalid_references.append(reference.id)
            else:
                canonical_references.append(
                    attr.evolve(reference, id=BibliographyId(entry["id"]))
                )

        if invalid_references:
            raise DataError(
                f"Unknown bibliography entries: {', '.join(invalid_references)}."
            )

        return tuple(canonical_references)
