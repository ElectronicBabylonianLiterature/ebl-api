import falcon

from ebl.context import Context
from ebl.dictionary.application.dictionary_service import Dictionary
from ebl.dictionary.application.pronunciation_service import PronunciationService
from ebl.dictionary.web.pronunciation import WordPronunciationResource
from ebl.dictionary.web.word_query_search import (
    NominalPatternsResource,
    WordQueryResource,
)
from ebl.dictionary.web.word_search import WordSearch
from ebl.dictionary.web.word_batch import (
    WordBatchResource,
    ProperNounCorrectionResource,
)
from ebl.dictionary.web.words import (
    WordsResource,
    WordsListResource,
    ProperNounCreationResource,
)


def create_dictionary_routes(api: falcon.App, context: Context):
    dictionary = Dictionary(
        context.word_repository,
        context.pronunciation_repository,
        context.bibliography_repository,
    )
    words = WordsResource(dictionary)
    word_search = WordSearch(dictionary)
    word_list = WordsListResource(dictionary)
    proper_noun_creation = ProperNounCreationResource(dictionary)
    context.pronunciation_repository.create_indexes()
    pronunciation = WordPronunciationResource(
        PronunciationService(
            context.word_repository,
            context.pronunciation_repository,
        )
    )
    api.add_route("/words/create-proper-noun", proper_noun_creation)
    api.add_route("/words/batch", WordBatchResource(dictionary))
    api.add_route(
        "/words/correct-proper-noun", ProperNounCorrectionResource(dictionary)
    )
    api.add_route("/words/search", WordQueryResource(dictionary))
    api.add_route("/words/nominal-patterns", NominalPatternsResource(dictionary))
    api.add_route("/words", word_search)
    api.add_route("/words/{object_id}", words)
    api.add_route("/words/{object_id}/pronunciation", pronunciation)
    api.add_route("/words/all", word_list)
