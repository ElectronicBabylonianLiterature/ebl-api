from typing import Dict, Optional, Sequence

from ebl.bibliography.application.bibliography_repository import BibliographyRepository
from ebl.bibliography.application.reference_documents import (
    bibliography_documents_by_lookup,
)
from ebl.errors import DataError

Documents = Dict[str, dict]


def _stripped(references: Sequence[dict]) -> list[dict]:
    return [
        {key: value for key, value in reference.items() if key != "document"}
        for reference in references
    ]


class WordReferences:
    def __init__(self, bibliography: Optional[BibliographyRepository]):
        self._bibliography = bibliography

    def documents(self, words: Sequence[dict]) -> Documents:
        ids = [
            reference["id"]
            for word in words
            for reference in word.get("references") or []
        ]
        if self._bibliography is None or not ids:
            return {}
        return bibliography_documents_by_lookup(ids, self._bibliography)

    def canonical(self, references: Sequence[dict]) -> tuple[list[dict], Documents]:
        stripped = _stripped(references)
        documents = self.documents([{"references": stripped}])
        if self._bibliography is None:
            return stripped, documents
        unknown = [ref["id"] for ref in stripped if ref["id"] not in documents]
        if unknown:
            raise DataError(f"Unknown bibliography entries: {', '.join(unknown)}.")
        canonical = [
            {**reference, "id": documents[reference["id"]]["id"]}
            for reference in stripped
        ]
        return canonical, {document["id"]: document for document in documents.values()}

    def attach(self, word: dict, documents: Documents) -> dict:
        if self._bibliography is None or not word.get("references"):
            return word
        return {
            **word,
            "references": [
                {**reference, "document": documents.get(reference["id"])}
                for reference in word["references"]
            ],
        }

    def hydrate(self, words: Sequence[dict]) -> list[dict]:
        documents = self.documents(words)
        return [self.attach(word, documents) for word in words]
