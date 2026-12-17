from abc import ABC, abstractmethod

from ebl.fragmentarium.application.annotation_target import AnnotationTarget
from ebl.fragmentarium.application.cropped_sign_image import CroppedSignImage


class CroppedSignImagesRepository(ABC):
    @abstractmethod
    def query_by_id(self, target: AnnotationTarget, image_id: str) -> CroppedSignImage:
        raise NotImplementedError
