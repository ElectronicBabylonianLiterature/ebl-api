from factory.declarations import LazyAttribute, Sequence
from factory.helpers import make_factory

from ebl.sumerian_dictionary.domain.sumerian_word import (
    AkkadianEquivalent,
    Attestation,
    AttingerHeadword,
    AttingerSense,
    AttingerSource,
    Citation,
    EmesalForm,
    Epsd2Sense,
    Epsd2Source,
    Match,
    Sources,
    SumerianWord,
)
from ebl.sumerian_dictionary.domain.sumerian_word_links import (
    Alias,
    CrossReference,
    WordLink,
)
from ebl.sumerian_dictionary.domain.sumerian_word_marks import HeadwordMark
from ebl.sumerian_dictionary.domain.sumerian_word_renderings import Rendering
from ebl.tests.factories.sumerian_dictionary_entry import (
    HEADWORD_NOTE_CALLS,
    NOTE,
    PERIODS,
    WORKS,
    attinger_form,
    base_rendering,
    compound_link,
    key_rendering,
    meanings,
    printed_rendering,
    tagged_form,
    variant_rendering,
)


AttingerSourceFactory = make_factory(
    AttingerSource,
    entry_id=Sequence(lambda n: f"att-{n:05d}"),
    node=Sequence(lambda n: f"node-{n}"),
    letter="L",
    depth=1,
    part_of_speech="N",
    headword=LazyAttribute(
        lambda _: AttingerHeadword(
            "lugal", "lugal, ES u₃-mu-un", (HeadwordMark(0, 5, "i"),)
        )
    ),
)

Epsd2SourceFactory = make_factory(
    Epsd2Source,
    oid=Sequence(lambda n: f"o{n:07d}"),
    headword="lugal[king]N",
    builds=("package",),
)

SumerianWordFactory = make_factory(
    SumerianWord,
    id=Sequence(lambda n: f"o{n:07d}"),
    citation_form=Sequence(lambda n: f"word{n}"),
    lemma=LazyAttribute(lambda word: tuple(word.citation_form.split(" "))),
    homonym="I",
    guide_word="word",
    pos="N",
    attinger_pos="N",
    language="SUMERIAN",
    uncertain=False,
    stems=(),
    determinatives=(),
    case_frame=(),
    emesal=(),
    attinger_senses=(),
    epsd2_senses=(),
    attinger_forms=(),
    epsd2_forms=(),
    attinger_key_renderings=(),
    attinger_variant_renderings=(),
    epsd2_base_renderings=(),
    epsd2_form_renderings=(),
    head=None,
    compounds=(),
    name_compounds=(),
    cross_references=(),
    aliases=(),
    akkadian_equivalents=(),
    citations=(),
    attinger_notes=(),
    attestation=LazyAttribute(lambda _: Attestation()),
    sources=LazyAttribute(lambda _: Sources(attinger=AttingerSourceFactory.build())),
    match=LazyAttribute(
        lambda word: Match("attinger-only", "none", word.citation_form, 0, False)
    ),
)


def build_complete_word() -> SumerianWord:
    return SumerianWordFactory.build(
        id="complete-word",
        atf="lugal",
        truncated=True,
        uncertain=True,
        language="EMESAL",
        stems=("lugal",),
        determinatives=("lu₂",),
        case_frame=("-e",),
        emesal=(EmesalForm("u₃-mu-un", "attinger"),),
        attinger_senses=(AttingerSense("roi", "fr", "att-04420"),),
        epsd2_senses=(Epsd2Sense("1.", "king", "en"),),
        attinger_forms=(attinger_form(),),
        epsd2_forms=(tagged_form(),),
        attinger_key_renderings=(key_rendering(),),
        attinger_variant_renderings=(variant_rendering(),),
        epsd2_base_renderings=(base_rendering(),),
        epsd2_form_renderings=(Rendering("lugal", ("𒈗",), True, ("ebl",)),),
        head=WordLink("o0000001", "lu₂", "I", "man"),
        compounds=(compound_link("o0000002", "lugal-ĝu₁₀"),),
        name_compounds=(compound_link("o0000003", "Lugal-banda"),),
        cross_references=(
            CrossReference(
                "compare",
                "nin",
                "homonym",
                (WordLink("o0000004", "nin"),),
                (WordLink("o0000005", "Nin-lil₂"),),
                True,
            ),
        ),
        aliases=(
            Alias(
                "{ĝeš}lugal",
                "equals",
                "att-1",
                "exact",
                "attinger",
                ("x",),
                True,
                printed_rendering(),
            ),
        ),
        akkadian_equivalents=(AkkadianEquivalent("šarru I", "borger", "L118"),),
        citations=(Citation("ELA", "12", "1.8.2.3", "c1823"),),
        attinger_notes=(NOTE,),
        attestation=Attestation(1200, PERIODS),
        sources=Sources(
            AttingerSourceFactory.build(
                headword=AttingerHeadword(
                    "lugal", "lugal", (HeadwordMark(0, 5, "i"),), HEADWORD_NOTE_CALLS
                )
            ),
            Epsd2SourceFactory.build(),
        ),
        match=Match(
            "exact", "spelling", "lugal", 1, True, "o0032435", "ok", "held", ("x",)
        ),
        attinger_verb_class="I",
        attinger_meanings=meanings(),
        attinger_works=WORKS,
    )
