from typing import Optional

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


class GridFsPronunciationRepository(PronunciationRepository):
    def __init__(self, database: Database, bucket: str = PRONUNCIATIONS_BUCKET):
        self._fs = GridFS(database, bucket)
        self._files = database[f"{bucket}.files"]

    def create_indexes(self) -> None:
        self._files.create_index(
            [("metadata.wordId", ASCENDING), ("metadata.engine", ASCENDING)]
        )

    def find(self, word_id: str, engine: str) -> Optional[File]:
        grid_out = self._fs.find_one(
            {"metadata.wordId": word_id, "metadata.engine": engine},
            sort=[("uploadDate", DESCENDING)],
        )
        return None if grid_out is None else GridFsFile(grid_out)

    def replace(self, metadata: PronunciationMetadata, audio: bytes) -> None:
        file_id = self._fs.put(
            audio,
            filename=f"{metadata.word_id}.mp3",
            contentType=PRONUNCIATION_CONTENT_TYPE,
            metadata={
                "wordId": metadata.word_id,
                "key": metadata.key,
                "ipa": metadata.ipa,
                "engine": metadata.engine,
            },
        )
        self._delete({"metadata.wordId": metadata.word_id, "_id": {"$ne": file_id}})

    def delete(self, word_id: str) -> None:
        self._delete({"metadata.wordId": word_id})

    def _delete(self, query: dict) -> None:
        for file in self._files.find(query, {"_id": True}):
            self._fs.delete(file["_id"])
