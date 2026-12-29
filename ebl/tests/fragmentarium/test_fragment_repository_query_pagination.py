from collections.abc import Sequence
from typing import cast
from unittest.mock import patch

from pymongo.database import Database

from ebl.common.domain.period import Period
from ebl.common.domain.scopes import Scope
from ebl.fragmentarium.application.fragment_query_summary_schema import (
    FragmentQueryResultSchema,
)
from ebl.fragmentarium.domain.fragment import Script
from ebl.fragmentarium.infrastructure.mongo_fragment_repository import (
    MongoFragmentRepository,
)
from ebl.tests.factories.fragment import FragmentFactory, TransliteratedFragmentFactory
from ebl.tests.fragmentarium.fragment_query_test_helpers import query_summary_of
from ebl.tests.fragmentarium.fragment_repository_test_helpers import (
    COLLECTION,
    create_transliteration_query_lines,
)
from ebl.transliteration.application.sign_repository import SignRepository
from ebl.transliteration.domain.museum_number import MuseumNumber
from ebl.transliteration.domain.sign import Sign


def test_query_fragmentarium_transliteration_limit_summary_preserves_order(
    fragment_repository: MongoFragmentRepository,
    sign_repository: SignRepository,
    signs: Sequence[Sign],
) -> None:
    for sign in signs:
        sign_repository.create(sign)

    fragments = [
        TransliteratedFragmentFactory.build(
            number=MuseumNumber.of(f"X.{index}"),
            script=Script(Period.LATE_BABYLONIAN),
        )
        for index in range(4)
    ]
    for index, fragment in enumerate(fragments):
        fragment_repository.create(fragment, sort_key=index)

    result = fragment_repository.query(
        {
            "transliteration": create_transliteration_query_lines(
                "KU", sign_repository
            ),
            "limit": 2,
            "offset": 1,
        }
    )

    assert result == FragmentQueryResultSchema().load(
        {
            "items": [
                query_summary_of(fragment, matching_lines=[0])
                for fragment in fragments[1:3]
            ],
            "matchCountTotal": 4,
            "totalDocuments": 4,
        }
    )


def test_query_fragmentarium_transliteration_limit_count_none(
    fragment_repository: MongoFragmentRepository,
    sign_repository: SignRepository,
    signs: Sequence[Sign],
) -> None:
    for sign in signs:
        sign_repository.create(sign)

    fragments = [
        TransliteratedFragmentFactory.build(
            number=MuseumNumber.of(f"X.{index}"),
            script=Script(Period.LATE_BABYLONIAN),
        )
        for index in range(3)
    ]
    fragment_repository.create_many(fragments)

    result = fragment_repository.query(
        {
            "transliteration": create_transliteration_query_lines(
                "KU", sign_repository
            ),
            "limit": 2,
            "count": "none",
        }
    )

    assert result.match_count_total is None
    assert result.is_match_count_total_exact is False
    assert result.has_next_page is None
    assert len(result.items) == 2


def test_query_fragmentarium_transliteration_limit_count_page(
    fragment_repository: MongoFragmentRepository,
    sign_repository: SignRepository,
    signs: Sequence[Sign],
) -> None:
    for sign in signs:
        sign_repository.create(sign)

    fragments = [
        TransliteratedFragmentFactory.build(
            number=MuseumNumber.of(f"X.{index}"),
            script=Script(Period.LATE_BABYLONIAN),
        )
        for index in range(3)
    ]
    for index, fragment in enumerate(fragments):
        fragment_repository.create(fragment, sort_key=index)

    result = fragment_repository.query(
        {
            "transliteration": create_transliteration_query_lines(
                "KU", sign_repository
            ),
            "limit": 2,
            "count": "page",
        }
    )
    last_page_result = fragment_repository.query(
        {
            "transliteration": create_transliteration_query_lines(
                "KU", sign_repository
            ),
            "limit": 2,
            "offset": 2,
            "count": "page",
        }
    )

    assert result.match_count_total is None
    assert result.is_match_count_total_exact is False
    assert result.has_next_page is True
    assert [item.museum_number for item in result.items] == [
        fragment.number for fragment in fragments[:2]
    ]
    assert last_page_result.match_count_total is None
    assert last_page_result.is_match_count_total_exact is False
    assert last_page_result.has_next_page is False
    assert [item.museum_number for item in last_page_result.items] == [
        fragments[2].number
    ]


def test_query_fragmentarium_limit_summary_hydrates_only_phase_one_ids(
    fragment_repository: MongoFragmentRepository,
    sign_repository: SignRepository,
    signs: Sequence[Sign],
) -> None:
    for sign in signs:
        sign_repository.create(sign)

    script = Script(Period.LATE_BABYLONIAN)
    visible_fragment = TransliteratedFragmentFactory.build(
        number=MuseumNumber.of("X.1"), script=script
    )
    hidden_fragment = TransliteratedFragmentFactory.build(
        number=MuseumNumber.of("X.2"),
        script=script,
        authorized_scopes=[Scope.READ_ITALIANNINEVEH_FRAGMENTS],
    )
    off_page_fragment = TransliteratedFragmentFactory.build(
        number=MuseumNumber.of("X.3"), script=script
    )
    fragment_repository.create(hidden_fragment, sort_key=0)
    fragment_repository.create(visible_fragment, sort_key=1)
    fragment_repository.create(off_page_fragment, sort_key=2)

    fragments = fragment_repository._fragments
    with patch.object(fragments, "aggregate", wraps=fragments.aggregate) as aggregate:
        result = fragment_repository.query(
            {
                "transliteration": create_transliteration_query_lines(
                    "KU", sign_repository
                ),
                "limit": 1,
            },
            user_scopes=(),
        )

    assert result == FragmentQueryResultSchema().load(
        {
            "items": [query_summary_of(visible_fragment, matching_lines=[0])],
            "matchCountTotal": 2,
            "totalDocuments": 2,
        }
    )
    _, hydration = aggregate.call_args_list
    assert hydration.args[0][0] == {
        "$match": {
            "_id": {"$in": [str(visible_fragment.number)]},
            "$or": [
                {"authorizedScopes": {"$exists": False}},
                {"authorizedScopes": {"$size": 0}},
            ],
        }
    }


def test_query_fragmentarium_number_limit_summary_parser_version_fallback(
    database: Database[dict[str, object]],
    fragment_repository: MongoFragmentRepository,
) -> None:
    fragment = FragmentFactory.build(number=MuseumNumber.of("X.500"))
    fragment_repository.create(fragment)
    database[COLLECTION].update_one(
        {"_id": str(fragment.number)}, {"$set": {"text.parser_version": None}}
    )

    dumped = cast(
        dict,
        FragmentQueryResultSchema().dump(
            fragment_repository.query({"number": str(fragment.number), "limit": 1})
        ),
    )

    assert dumped["items"][0]["matchingLinePreview"]["parserVersion"] is not None


def test_query_fragmentarium_number_limit_summary_uses_bulk_photo_lookup(
    database: Database[dict[str, object]],
    fragment_repository: MongoFragmentRepository,
) -> None:
    fragment = FragmentFactory.build(number=MuseumNumber.of("X.501"))
    fragment_repository.create(fragment)
    database["photos.files"].insert_one({"filename": f"{fragment.number}.jpg"})

    assert fragment_repository.query(
        {"number": str(fragment.number), "limit": 1}
    ) == FragmentQueryResultSchema().load(
        {
            "items": [query_summary_of(fragment, has_photo=True)],
            "matchCountTotal": 0,
            "totalDocuments": 1,
        }
    )
