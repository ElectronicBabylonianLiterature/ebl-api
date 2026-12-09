import os
from base64 import b64decode

import falcon
import sentry_sdk
from Cryptodome.PublicKey import RSA
from falcon_auth import FalconAuthMiddleware, MultiAuthBackend, NoneAuthBackend
from pymongo import MongoClient
from sentry_sdk.integrations.falcon import FalconIntegration
import althaia
import ebl.error_handler
from ebl.bibliography.infrastructure.bibliography import MongoBibliographyRepository
from ebl.bibliography.web.bootstrap import create_bibliography_routes
from ebl.cache.application.cache import create_cache
from ebl.cache.application.custom_cache import ChapterCache
from ebl.cache.infrastructure.mongo_cache_repository import MongoCacheRepository
from ebl.cache.infrastructure.mongo_chapter_cache_state import MongoChapterCacheState
from ebl.changelog import Changelog
from ebl.context import Context
from ebl.corpus.infrastructure.mongo_text_repository import MongoTextRepository
from ebl.corpus.web.bootstrap import create_corpus_routes
from ebl.dictionary.infrastructure.azure_pronunciation_renderer import (
    DEFAULT_REGION,
    AzurePronunciationRenderer,
)
from ebl.dictionary.infrastructure.grid_fs_pronunciation_repository import (
    GridFsPronunciationRepository,
)
from ebl.dictionary.infrastructure.word_repository import MongoWordRepository
from ebl.dictionary.web.bootstrap import create_dictionary_routes
from ebl.ebl_ai_client import EblAiClient
from ebl.files.infrastructure.grid_fs_file_repository import GridFsFileRepository
from ebl.files.web.bootstrap import create_files_route
from ebl.markup.web.bootstrap import create_markup_routes
from ebl.fragmentarium.infrastructure.cropped_sign_images_repository import (
    MongoCroppedSignImagesRepository,
)
from ebl.fragmentarium.infrastructure.mongo_annotations_repository import (
    MongoAnnotationsRepository,
)
from ebl.fragmentarium.infrastructure.mongo_fragment_repository import (
    MongoFragmentRepository,
)
from ebl.fragmentarium.web.bootstrap import create_fragmentarium_routes
from ebl.lemmatization.infrastrcuture.mongo_suggestions_finder import (
    MongoLemmaRepository,
)
from ebl.lemmatization.web.bootstrap import create_lemmatization_routes
from ebl.signs.infrastructure.mongo_mes_zl_kap2_repository import (
    MongoMesZlKap2Repository,
)
from ebl.signs.infrastructure.mongo_sign_repository import MongoSignRepository
from ebl.signs.web.bootstrap import create_signs_routes
from ebl.afo_register.web.bootstrap import create_afo_register_routes
from ebl.dossiers.web.bootstrap import create_dossiers_routes
from ebl.provenance.web.bootstrap import create_provenance_routes
from ebl.realia.infrastructure.mongo_realia_repository import MongoRealiaRepository
from ebl.realia.web.bootstrap import create_realia_routes
from ebl.sumerian_dictionary.infrastructure.mongo_sumerian_word_repository import (
    MongoSumerianWordRepository,
)
from ebl.sumerian_dictionary.web.bootstrap import create_sumerian_dictionary_routes
from ebl.transliteration.application.parallel_line_injector import ParallelLineInjector
from ebl.transliteration.infrastructure.mongo_parallel_repository import (
    MongoParallelRepository,
)
from ebl.afo_register.infrastructure.mongo_afo_register_repository import (
    MongoAfoRegisterRepository,
)
from ebl.dossiers.infrastructure.mongo_dossiers_repository import (
    MongoDossiersRepository,
)
from ebl.users.domain.user import Guest
from ebl.users.web.user_request import UserRequest
from ebl.users.infrastructure.auth0 import Auth0Backend
from ebl.fragmentarium.infrastructure.mongo_findspot_repository import (
    MongoFindspotRepository,
)
from ebl.provenance.infrastructure.mongo_provenance_repository import (
    MongoProvenanceRepository,
)
from ebl.provenance.application.provenance_service import ProvenanceService
from ebl.media.web.bootstrap import create_media_runtime

althaia.patch()


def decode_certificate(encoded_certificate):
    certificate = b64decode(encoded_certificate).decode()
    return RSA.import_key(certificate).exportKey("PEM")


def set_sentry_user(id_: str) -> None:
    sentry_sdk.set_user({"id": id_})


def create_context() -> Context:
    ebl_ai_client = EblAiClient(os.environ["EBL_AI_API"])
    client: MongoClient = MongoClient(os.environ["MONGODB_URI"])
    database = client.get_database(os.environ.get("MONGODB_DB"))
    auth_backend = Auth0Backend(
        decode_certificate(os.environ["AUTH0_PEM"]),
        os.environ["AUTH0_AUDIENCE"],
        os.environ["AUTH0_ISSUER"],
        set_sentry_user,
    )
    guest_backend = NoneAuthBackend(Guest)
    cache = create_cache()
    cache_repository = MongoCacheRepository(database)
    cache_repository.create_indexes()
    custom_cache = ChapterCache(cache_repository, MongoChapterCacheState(database))
    provenance_repository = MongoProvenanceRepository(database)
    provenance_service = ProvenanceService(provenance_repository)
    return Context(
        ebl_ai_client=ebl_ai_client,
        auth_backend=MultiAuthBackend(auth_backend, guest_backend),
        cropped_sign_images_repository=MongoCroppedSignImagesRepository(database),
        word_repository=MongoWordRepository(database),
        sign_repository=MongoSignRepository(database),
        public_file_repository=GridFsFileRepository(database, "fs"),
        photo_repository=GridFsFileRepository(database, "photos"),
        folio_repository=GridFsFileRepository(database, "folios"),
        thumbnail_repository=GridFsFileRepository(database, "thumbnails"),
        fragment_repository=MongoFragmentRepository(database, provenance_service),
        changelog=Changelog(database),
        bibliography_repository=MongoBibliographyRepository(database),
        text_repository=MongoTextRepository(database, provenance_service),
        annotations_repository=MongoAnnotationsRepository(database),
        lemma_repository=MongoLemmaRepository(database),
        afo_register_repository=MongoAfoRegisterRepository(database),
        dossiers_repository=MongoDossiersRepository(database, provenance_service),
        findspot_repository=MongoFindspotRepository(database, provenance_service),
        provenance_repository=provenance_repository,
        provenance_service=provenance_service,
        realia_repository=MongoRealiaRepository(database),
        sumerian_word_repository=MongoSumerianWordRepository(database),
        mes_zl_kap2_repository=MongoMesZlKap2Repository(database),
        pronunciation_repository=GridFsPronunciationRepository(database),
        pronunciation_renderer=AzurePronunciationRenderer(
            os.environ.get("AZURE_SPEECH_KEY"),
            os.environ.get("AZURE_SPEECH_REGION") or DEFAULT_REGION,
        ),
        custom_cache=custom_cache,
        cache=cache,
        parallel_line_injector=ParallelLineInjector(MongoParallelRepository(database)),
        media=(
            create_media_runtime(database)
            if os.environ.get("MEDIA_API_ENABLED", "false").lower() == "true"
            else None
        ),
    )


def create_api(context: Context) -> falcon.App:
    auth_middleware = FalconAuthMiddleware(context.auth_backend)
    api = falcon.App(
        cors_enable=True,
        middleware=[auth_middleware, context.cache.middleware],
        request_type=UserRequest,
    )
    ebl.error_handler.set_up(api)
    return api


def create_app(context: Context, issuer: str = "", audience: str = ""):
    api = create_api(context)

    create_signs_routes(api, context)
    create_bibliography_routes(api, context)
    create_corpus_routes(api, context)
    create_dictionary_routes(api, context)
    create_files_route(api, context)
    create_fragmentarium_routes(api, context)
    create_lemmatization_routes(api, context)
    create_markup_routes(api, context)
    create_afo_register_routes(api, context)
    create_dossiers_routes(api, context)
    create_provenance_routes(api, context)
    create_realia_routes(api, context)
    create_sumerian_dictionary_routes(api, context)

    return api


def get_app():
    sentry_sdk.init(dsn=os.environ["SENTRY_DSN"], integrations=[FalconIntegration()])
    context = create_context()
    return create_app(context, os.environ["AUTH0_ISSUER"], os.environ["AUTH0_AUDIENCE"])
