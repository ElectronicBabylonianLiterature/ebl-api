from abc import ABC, abstractmethod
from typing import Sequence

from ebl.signs.domain.mes_zl_kap2 import MesZlKap2Entry


class MesZlKap2Repository(ABC):
    @abstractmethod
    def find_by_numbers(self, numbers: Sequence[str]) -> Sequence[MesZlKap2Entry]:
        raise NotImplementedError()

    @abstractmethod
    def find_by_sign(
        self, sign_name: str, numbers: Sequence[str]
    ) -> Sequence[MesZlKap2Entry]:
        """The entries of the MesZL numbers, then those naming the sign."""
        raise NotImplementedError()
