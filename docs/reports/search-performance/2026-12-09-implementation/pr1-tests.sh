#!/usr/bin/env bash
# Run from this revision's root inside the API Dev Container.
set -eu
export CI=true MONGODB_DB=ebl_search_pr1_tests_6004
export MONGODB_URI="mongodb://127.0.0.1:27017/$MONGODB_DB"
export SENTRY_DSN='' EBL_AI_API=http://127.0.0.1:19999 AUTH0_AUDIENCE=local
export AUTH0_ISSUER=http://127.0.0.1:19999/
AUTH0_PEM=$(awk '/^  AUTH0_PEM: / {print $2; exit}' .github/workflows/main.yml)
export AUTH0_PEM
export PYTHONPATH="$PWD"
tests=(
  ebl/tests/fragmentarium/test_transliteration_query_factory.py
  ebl/tests/transliteration/test_transliteration_query{,_branches}.py
  ebl/tests/corpus/test_{corpus_lemma_matcher,corpus_query_route,corpus_query_pagination_route,corpus_query_chapter_identity,mongo_text_repository_query}.py
  ebl/tests/common/test_parameter_parser.py
  ebl/tests/fragmentarium/test_fragment_query_{pipeline,identity,document_counts}.py
  ebl/tests/fragmentarium/test_fragment_repository_query{,_summary,_pagination,_findspot_id}.py
  ebl/tests/fragmentarium/test_fragment_query_summary_{defaults,edge_contracts}.py
  ebl/tests/fragmentarium/test_fragment_pattern_matcher_site.py
  ebl/tests/fragmentarium/test_fragments_query_multi_findspot_id.py
  ebl/tests/fragmentarium/test_fragment_repository_filters.py
  ebl/tests/fragmentarium/test_fragment_query*location*.py
  ebl/tests/fragmentarium/test_fragment_query*preview*.py
  ebl/tests/fragmentarium/test_fragments_search_route_{preview*,pagination,transliteration,filters}.py
  ebl/tests/fragmentarium/test_fragment_{read_scopes,repository_scope_compatibility}.py
)
python -m pytest -q --disable-warnings --tb=short "${tests[@]}"
