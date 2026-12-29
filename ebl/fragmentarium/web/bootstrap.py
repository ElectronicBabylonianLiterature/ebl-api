import falcon

from ebl.context import Context
from ebl.dictionary.application.dictionary_service import Dictionary
from ebl.fragmentarium.application.fragment_finder import FragmentFinder
from ebl.fragmentarium.application.fragment_matcher import FragmentMatcher
from ebl.fragmentarium.application.fragmentarium import Fragmentarium
from ebl.fragmentarium.web.annotations import AnnotationResource
from ebl.fragmentarium.web.edition import EditionResource
from ebl.fragmentarium.web.findspots import FindspotResource
from ebl.fragmentarium.web.findspot_map_data import FindspotMapDataResource
from ebl.fragmentarium.web.findspot_map_location import FindspotMapLocationResource
from ebl.fragmentarium.web.folio_pager import FolioPagerResource
from ebl.fragmentarium.web.folios import FoliosResource
from ebl.fragmentarium.web.fragment_genre import FragmentGenreResource
from ebl.fragmentarium.web.fragment_script import FragmentScriptResource
from ebl.fragmentarium.web.fragment_date import (
    FragmentDateResource,
    FragmentDatesInTextResource,
)
from ebl.fragmentarium.web.fragment_matcher import FragmentMatcherResource
from ebl.fragmentarium.web.fragment_pager import make_fragment_pager_resource
from ebl.fragmentarium.web.fragment_search import FragmentSearch
from ebl.fragmentarium.web.fragments import (
    FragmentAuthorizedScopesResource,
    FragmentsQueryResource,
    FragmentsResource,
    FragmentsListResource,
    FragmentsRetrieveAllResource,
)
from ebl.fragmentarium.web.fragment_signs_resources import (
    make_latest_additions_resource,
    make_all_fragment_signs_resource,
    make_all_fragment_ocred_signs_resource,
)
from ebl.fragmentarium.web.dtos import FragmentDtoFactory
from ebl.fragmentarium.web.genres import GenresResource
from ebl.fragmentarium.web.lemma_annotation import (
    LemmaAnnotationResource,
    AutofillLemmasResource,
)
from ebl.fragmentarium.web.named_entities import NamedEntityResource
from ebl.fragmentarium.web.periods import PeriodsResource
from ebl.fragmentarium.web.lemmatizations import LemmatizationResource
from ebl.fragmentarium.web.photo import PhotoResource
from ebl.fragmentarium.web.references import ReferencesResource
from ebl.fragmentarium.web.statistics import make_statistics_resource
from ebl.fragmentarium.web.archaeology import ArchaeologyResource
from ebl.fragmentarium.web.fragments_afo_register import (
    AfoRegisterFragmentsQueryResource,
)
from ebl.fragmentarium.application.findspot_map_data_service import (
    FindspotMapDataService,
)
from ebl.corpus.web.chapters import ChaptersByFragmentResource
from ebl.corpus.application.corpus import Corpus, CorpusDependencies
from ebl.fragmentarium.web.colophons import ColophonResource, ColophonNamesResource
from ebl.media.application.media_access import legacy_photos_enabled
from ebl.media.web.bootstrap import create_media_routes
from ebl.media.web.fragment_media_enricher import FragmentMediaEnricher


def create_fragmentarium_routes(api: falcon.App, context: Context) -> None:
    if legacy_photos_enabled() and context.media is None:
        raise ValueError("LEGACY_PHOTOS_ENABLED requires MEDIA_API_ENABLED=true")
    context.fragment_repository.create_indexes()
    context.annotations_repository.create_indexes()

    provenance_service = context.provenance_service
    fragmentarium = Fragmentarium(context.fragment_repository)

    photos = context.photo_repository if legacy_photos_enabled() else None
    finder = FragmentFinder(
        context.get_bibliography(),
        context.fragment_repository,
        Dictionary(context.word_repository),
        context.photo_repository,
        context.folio_repository,
        context.thumbnail_repository,
        context.parallel_line_injector,
        legacy_photo_status=False,
    )
    updater = context.get_fragment_updater()
    corpus = Corpus(
        CorpusDependencies(
            repository=context.text_repository,
            bibliography=context.get_bibliography(),
            changelog=context.changelog,
            sign_repository=context.sign_repository,
            parallel_line_injector=context.parallel_line_injector,
            provenance_service=provenance_service,
        )
    )
    statistics = make_statistics_resource(context.cache, fragmentarium)
    media_service = context.media.service if context.media else None
    media = FragmentMediaEnricher(
        media_service,
        photos.query_if_file_exists if photos is not None else None,
        context.media.tiles if context.media else None,
    )
    dto_factory = FragmentDtoFactory(context.realia_repository, media)
    fragments = FragmentsResource(
        finder, dto_factory, include_text_revision=context.media is not None
    )

    fragments_retrieve_all = FragmentsRetrieveAllResource(
        context.fragment_repository,
        photos,
        context.realia_repository,
        media,
    )
    fragment_genre = FragmentGenreResource(updater, dto_factory)
    fragment_script = FragmentScriptResource(updater, dto_factory)
    fragment_date = FragmentDateResource(updater, dto_factory)
    fragment_dates_in_text = FragmentDatesInTextResource(updater, dto_factory)

    fragment_matcher = FragmentMatcherResource(
        FragmentMatcher(context.fragment_repository)
    )
    fragment_search = FragmentSearch(
        fragmentarium,
        finder,
        context.get_transliteration_query_factory(),
        context.cache,
    )
    fragment_query = FragmentsQueryResource(
        context.fragment_repository,
        context.get_transliteration_query_factory(),
        context.bibliography_repository,
        media,
    )
    afo_register_fragments_query = AfoRegisterFragmentsQueryResource(
        context.fragment_repository, finder
    )
    latest_additions_query = make_latest_additions_resource(
        context.fragment_repository, context.cache
    )
    genres = GenresResource()
    periods = PeriodsResource()
    lemmatization = LemmatizationResource(updater, dto_factory)
    lemma_annotation = LemmaAnnotationResource(updater, dto_factory)
    lemma_autofill = AutofillLemmasResource(
        context.fragment_repository, context.word_repository
    )
    references = ReferencesResource(updater, dto_factory)
    edition = EditionResource(
        updater, context.get_transliteration_update_factory(), dto_factory
    )
    scopes = FragmentAuthorizedScopesResource(
        context.fragment_repository, finder, updater, dto_factory
    )
    archaeology = ArchaeologyResource(updater, provenance_service, dto_factory)
    colophon = ColophonResource(updater, dto_factory)
    annotations = AnnotationResource(context.get_annotations_service())
    fragment_pager = make_fragment_pager_resource(finder, context.cache)
    folio_pager = FolioPagerResource(finder)
    folios = FoliosResource(finder)
    chapters = ChaptersByFragmentResource(corpus, finder)
    findspots = FindspotResource(context.findspot_repository)
    findspot_map_service = FindspotMapDataService(
        context.findspot_repository,
        context.fragment_repository,
        context.map_artifact_repository,
    )
    findspot_map_data = FindspotMapDataResource(
        findspot_map_service, provenance_service
    )
    findspot_map_location = FindspotMapLocationResource(findspot_map_service)

    all_fragments = FragmentsListResource(context.fragment_repository)
    all_signs = make_all_fragment_signs_resource(
        context.fragment_repository, context.cache
    )
    all_ocred_signs = make_all_fragment_ocred_signs_resource(
        context.fragment_repository, context.cache
    )
    colophon_names = ColophonNamesResource(context.fragment_repository)
    named_entities = NamedEntityResource(
        finder, updater, context.realia_repository, dto_factory
    )

    routes = [
        ("/fragments", fragment_search),
        ("/fragments/retrieve-all", fragments_retrieve_all),
        ("/fragments/{number}/match", fragment_matcher),
        ("/fragments/{number}/genres", fragment_genre),
        ("/fragments/{number}/script", fragment_script),
        ("/fragments/{number}/date", fragment_date),
        ("/fragments/{number}/dates-in-text", fragment_dates_in_text),
        ("/fragments/{number}", fragments),
        ("/fragments/{number}/pager", fragment_pager),
        ("/fragments/{number}/lemmatization", lemmatization),
        ("/fragments/{number}/lemma-annotation", lemma_annotation),
        ("/fragments/{number}/collect-lemmas", lemma_autofill),
        ("/fragments/{number}/references", references),
        ("/fragments/{number}/edition", edition),
        ("/fragments/{number}/archaeology", archaeology),
        ("/fragments/{number}/colophon", colophon),
        ("/fragments/{number}/annotations", annotations),
        ("/fragments/{number}/corpus", chapters),
        ("/genres", genres),
        ("/periods", periods),
        ("/statistics", statistics),
        ("/fragments/{number}/pager/{folio_name}/{folio_number}", folio_pager),
        ("/folios/{name}/{number}", folios),
        ("/fragments/query", fragment_query),
        ("/fragments/query-by-traditional-references", afo_register_fragments_query),
        ("/fragments/latest", latest_additions_query),
        ("/fragments/all", all_fragments),
        ("/fragments/all-signs", all_signs),
        ("/fragments/all-ocred-signs", all_ocred_signs),
        ("/fragments/colophon-names", colophon_names),
        ("/findspots", findspots),
        ("/findspots/map-data", findspot_map_data),
        ("/findspots/{findspot_id}/map-location", findspot_map_location),
        ("/fragments/{number}/scopes", scopes),
        ("/fragments/{number}/named-entities", named_entities),
    ]

    for uri, resource in routes:
        api.add_route(uri, resource)
    if photos is not None and media_service is not None:
        photo = PhotoResource(finder, media_service)
        api.add_route("/fragments/{number}/thumbnail/{resolution}", photo)
        api.add_route("/fragments/{number}/photo", photo)
    if context.media is not None:
        create_media_routes(api, context.fragment_repository, context.media)
