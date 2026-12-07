"""What the bibliography editor does to an entry before it submits it.

A Python model of Citation.js 0.6.9, which the editor runs on every entry:
`Cite` input ends in `util.upgradeCsl` (`lib/util/csl.js`), and every
`Cite.get`/`format` output runs `clean()` (`lib/plugins/input/csl.js`),
which drops any field or type outside the tables below. JavaScript does not
run in this repository's CI, so the tables are copied from that release.
"""

from typing import Any

CITATION_JS_0_6_9_FIELDS = frozenset(
    """
    author chair collection-editor compiler composer container-author
    contributor curator director editor editorial-director executive-producer
    guest host interviewer illustrator narrator organizer original-author
    performer producer reviewed-author recipient script-writer series-creator
    translator accessed available-date container event-date issued
    original-date submitted type categories custom id language
    journalAbbreviation shortTitle abstract annote archive archive_collection
    archive_location archive-place authority call-number chapter-number
    citation-number citation-key citation-label collection-number
    collection-title container-title container-title-short dimensions division
    DOI edition event event-title event-place first-reference-note-number genre
    ISBN ISSN issue jurisdiction keyword locator medium note number
    number-of-pages number-of-volumes original-publisher
    original-publisher-place original-title page page-first part-number
    part-title PMCID PMID printing publisher publisher-place references
    reviewed-title reviewed-genre scale section source status supplement title
    title-short URL version volume volume-title volume-title-short year-suffix
    """.split()
)

CITATION_JS_0_6_9_TYPES = frozenset(
    """
    article article-journal article-magazine article-newspaper bill book
    broadcast chapter classic collection dataset document entry
    entry-dictionary entry-encyclopedia event figure graphic hearing interview
    legal_case legislation manuscript map motion_picture musical_score pamphlet
    paper-conference patent performance periodical personal_communication post
    post-weblog regulation report review review-book software song speech
    standard thesis treaty webpage
    """.split()
)

CITATION_JS_0_6_9_TYPE_REWRITES = frozenset({("book", "software")})
CITATION_JS_0_6_9_FIELD_RENAMES = {"event": "event-title"}


def upgrade_csl(entry: dict[str, Any]) -> dict[str, Any]:
    upgraded = {
        CITATION_JS_0_6_9_FIELD_RENAMES.get(field, field): value
        for field, value in entry.items()
    }
    if upgraded.get("type") == "book" and "version" in upgraded:
        upgraded["type"] = "software"
    return upgraded


def clean(entry: dict[str, Any]) -> dict[str, Any]:
    return {
        field: value
        for field, value in entry.items()
        if field in CITATION_JS_0_6_9_FIELDS
        and (field != "type" or value in CITATION_JS_0_6_9_TYPES)
    }


def edit_in_editor(entry: dict[str, Any], **changes: Any) -> dict[str, Any]:
    return clean(upgrade_csl({**entry, **changes}))
