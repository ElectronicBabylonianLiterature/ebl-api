import attr
from typing import Optional
from falcon_auth.backends import AuthBackend
from falcon_caching import Cache

from ebl.bibliography.application.bibliography import Bibliography
from ebl.bibliography.application.bibliography_repository import BibliographyRepository
from ebl.cache.application.custom_cache import ChapterCache
from ebl.changelog import Changelog
from ebl.corpus.infrastructure.mongo_text_repository import MongoTextRepository
from ebl.dictionary.application.word_repository import WordRepository
from ebl.ebl_ai_client import EblAiClient
from ebl.files.application.file_repository import FileRepository
from ebl.fragmentarium.application.annotations_repository import AnnotationsRepository
from ebl.fragmentarium.application.annotations_service import AnnotationsService
from ebl.fragmentarium.application.fragment_repository import FragmentRepository
from ebl.fragmentarium.application.fragment_updater import FragmentUpdater
from ebl.fragmentarium.application.map_artifact_repository import (
    MapArtifactRepository,
)
from ebl.fragmentarium.application.transliteration_update_factory import (
    TransliterationUpdateFactory,
)
from ebl.fragmentarium.infrastructure.cropped_sign_images_repository import (
    MongoCroppedSignImagesRepository,
)
from ebl.lemmatization.application.suggestion_finder import LemmaRepository
from ebl.signs.application.mes_zl_kap2_repository import MesZlKap2Repository
from ebl.transliteration.application.parallel_line_injector import ParallelLineInjector
from ebl.transliteration.application.sign_repository import SignRepository
from ebl.transliteration.application.transliteration_query_factory import (
    TransliterationQueryFactory,
)
from ebl.afo_register.application.afo_register_repository import AfoRegisterRepository
from ebl.fragmentarium.infrastructure.mongo_findspot_repository import (
    MongoFindspotRepository,
)
from ebl.dossiers.application.dossiers_repository import DossiersRepository
from ebl.provenance.application.provenance_repository import ProvenanceRepository
from ebl.provenance.application.provenance_service import ProvenanceService
from ebl.realia.application.realia_repository import RealiaRepository
from ebl.media.application.media_access import legacy_photos_enabled
from ebl.media.application.media_runtime import MediaRuntime
from ebl.sumerian_dictionary.application.sumerian_word_repository import (
    SumerianWordRepository,
)


@attr.s(auto_attribs=True, frozen=True)
class Context:
    ebl_ai_client: EblAiClient
    auth_backend: AuthBackend
    cropped_sign_images_repository: MongoCroppedSignImagesRepository
    word_repository: WordRepository
    sign_repository: SignRepository
    public_file_repository: FileRepository
    photo_repository: FileRepository
    folio_repository: FileRepository
    thumbnail_repository: FileRepository
    fragment_repository: FragmentRepository
    changelog: Changelog
    bibliography_repository: BibliographyRepository
    text_repository: MongoTextRepository
    annotations_repository: AnnotationsRepository
    lemma_repository: LemmaRepository
    findspot_repository: MongoFindspotRepository
    custom_cache: ChapterCache
    cache: Cache
    parallel_line_injector: ParallelLineInjector
    afo_register_repository: AfoRegisterRepository
    dossiers_repository: DossiersRepository
    provenance_repository: ProvenanceRepository
    provenance_service: ProvenanceService
    realia_repository: RealiaRepository
    sumerian_word_repository: SumerianWordRepository
    mes_zl_kap2_repository: MesZlKap2Repository
    map_artifact_repository: MapArtifactRepository = attr.Factory(MapArtifactRepository)
    media: Optional[MediaRuntime] = None

    def get_bibliography(self):
        return Bibliography(self.bibliography_repository, self.changelog)

    def get_annotations_service(self) -> AnnotationsService | None:
        if self.media is None:
            return None
        return AnnotationsService(
            self.annotations_repository, self.media, self.ebl_ai_client, self.changelog
        )

    def get_fragment_updater(self):
        return FragmentUpdater(
            self.fragment_repository,
            self.changelog,
            self.get_bibliography(),
            self.photo_repository
            if self.media is None and legacy_photos_enabled()
            else None,
            self.parallel_line_injector,
        )

    def get_transliteration_update_factory(self):
        return TransliterationUpdateFactory(self.sign_repository)

    def get_transliteration_query_factory(self):
        return TransliterationQueryFactory(self.sign_repository)
