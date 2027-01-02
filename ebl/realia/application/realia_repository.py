from abc import ABC, abstractmethod
from typing import Sequence

from ebl.realia.domain.realia_entry import RealiaEntry
from ebl.realia.domain.realia_search_page import RealiaSearchPage


class RealiaRepository(ABC):
    @abstractmethod
    def create_indexes(self) -> None:
        raise NotImplementedError()

    @abstractmethod
    def find(self, id_: str) -> RealiaEntry:
        raise NotImplementedError()

    @abstractmethod
    def find_by_realia_id(self, realia_id: str) -> RealiaEntry:
        raise NotImplementedError()

    @abstractmethod
    def find_by_realia_ids(self, realia_ids: Sequence[str]) -> Sequence[RealiaEntry]:
        raise NotImplementedError()

    @abstractmethod
    def search(self, query: str) -> Sequence[RealiaEntry]:
        raise NotImplementedError()

    @abstractmethod
    def search_page(self, query: str, limit: int, offset: int = 0) -> RealiaSearchPage:
        raise NotImplementedError()

    @abstractmethod
    def list_non_redirect_ids(self) -> Sequence[str]:
        raise NotImplementedError()
