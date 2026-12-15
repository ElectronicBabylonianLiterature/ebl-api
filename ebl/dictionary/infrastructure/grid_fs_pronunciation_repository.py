from typing import Optional, Sequence

from gridfs import GridFS
from pymongo import ASCENDING, DESCENDING
from pymongo.database import Database

from ebl.dictionary.application.pronunciation_repository import (
    PronunciationMetadata,
    PronunciationRepository,
)
from ebl.dictionary.domain.pronunciation import PRONUNCIATION_CONTENT_TYPE
from ebl.files.application.file_repository import File
from ebl.files.infrastructure.grid_fs_file_repository import GridFsFile

PRONUNCIATIONS_BUCKET = "pronunciations"
NEWEST_FIRST = [("_id", DESCENDING)]


class GridFsPronunciationRepository(PronunciationRepository):
    def __init__(self, database: Database, bucket: str = PRONUNCIATIONS_BUCKET):
        self._fs = GridFS(database, bucket)
        self._files = database[f"{bucket}.files"]

    def create_indexes(self) -> None:
        self._files.create_index(
            [("metadata.wordId", ASCENDING), ("metadata.engine", ASCENDING)]
        )

    def find(self, word_id: str, lemma: Sequence[str], engine: str) -> Optional[File]:
        query = {"metadata.wordId": word_id, "metadata.lemma": list(lemma)}
        grid_out = self._fs.find_one(
            {**query, "metadata.engine": engine}, sort=NEWEST_FIRST
        ) or self._fs.find_one(query, sort=NEWEST_FIRST)
        return None if grid_out is None else GridFsFile(grid_out)

    def replace(self, metadata: PronunciationMetadata, audio: bytes) -> None:
        file_id = self._fs.put(
            audio,
            filename=f"{metadata.word_id}.mp3",
            contentType=PRONUNCIATION_CONTENT_TYPE,
            metadata={
                "wordId": metadata.word_id,
                "lemma": list(metadata.lemma),
                "key": metadata.key,
                "ipa": metadata.ipa,
                "engine": metadata.engine,
            },
        )
        self._delete(
            {
                "metadata.wordId": metadata.word_id,
                "metadata.lemma": list(metadata.lemma),
                "metadata.engine": metadata.engine,
                "_id": {"$lt": file_id},
            }
        )

    def delete_other_lemmas(self, word_id: str, lemma: Sequence[str]) -> None:
        self._delete(
            {"metadata.wordId": word_id, "metadata.lemma": {"$ne": list(lemma)}}
        )

    def _delete(self, query: dict) -> None:
        for file in self._files.find(query, {"_id": True}):
            self._fs.delete(file["_id"])
