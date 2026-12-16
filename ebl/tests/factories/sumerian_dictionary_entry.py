from ebl.sumerian_dictionary.domain.sumerian_word import (
    AttestationPeriod,
    AttingerForm,
    Epsd2Form,
    FormTag,
    FormTagCode,
)
from ebl.sumerian_dictionary.domain.sumerian_word_links import CompoundLink
from ebl.sumerian_dictionary.domain.sumerian_word_marks import (
    AttingerNote,
    HeadwordMark,
    MarkedText,
    NoteCall,
    PartMark,
    PartNoteCall,
)
from ebl.sumerian_dictionary.domain.sumerian_word_meanings import (
    Division,
    Sense,
    SenseGroup,
    TreeAttestation,
    Work,
)
from ebl.sumerian_dictionary.domain.sumerian_word_renderings import (
    AttingerVariantRendering,
    Epsd2BaseRendering,
    PrintedRendering,
    RenderedPart,
    SignCandidate,
    SignedRendering,
    SignListNumber,
    SignPosition,
    UnrenderedToken,
)

KAL = SignCandidate("KAL", "𒆗", "ebl")
GLOSS_SIGN = SignPosition("zi", "sign", (SignCandidate("ZI", "𒍣", "ebl"),), gloss=True)


def key_rendering() -> SignedRendering:
    return SignedRendering(
        spelling="kala-g",
        cuneiform=("𒆗",),
        complete=True,
        signs=(
            SignPosition("kala", "sign", (KAL,)),
            SignPosition("g", "grammar"),
            SignPosition(
                "maru",
                "sign",
                (
                    SignCandidate("TE@g", "𒋼", "ogsl", "ebl"),
                    SignCandidate("TUR", "𒌉", "ebl"),
                ),
            ),
        ),
        sign_lists=("ebl",),
    )


def variant_rendering() -> AttingerVariantRendering:
    return AttingerVariantRendering(
        spelling="lu₂-ga-al",
        cuneiform=("𒇽?",),
        complete=False,
        signs=(
            SignPosition("lu₂", "sign", (SignCandidate("LU₂", "𒇽", "ebl"),)),
            SignPosition("ga", "unresolved"),
            SignPosition(
                "en", "sign", (SignCandidate("EN", "𒂗", "ebl"),), printed="e(n)"
            ),
            SignPosition("a", "sign", (SignCandidate("A", "𒀀", "ebl"),), optional=True),
        ),
        printed="˹lu˺-ga-al",
        sign_lists=("ebl", "ogsl"),
        unrendered=(UnrenderedToken("ga", "noCharacter"),),
        known_wrong_characters=("𒇽",),
    )


def base_rendering() -> Epsd2BaseRendering:
    lak = SignCandidate(
        "LAK672",
        "",
        "ebl",
        known_wrong_character=True,
        form_of=("GAL",),
        list_number=SignListNumber("LAK", "672"),
    )
    return Epsd2BaseRendering(
        spelling="{+zi}ak-lu",
        cuneiform=("𒍣𒀝?",),
        complete=False,
        signs=(
            GLOSS_SIGN,
            SignPosition("ak", "sign", (SignCandidate("AK", "𒀝", "ebl"),)),
            SignPosition("lu", "sign", (lak,), determinative=True),
        ),
        doubtful=True,
        sign_lists=("ebl",),
    )


def tagged_form() -> Epsd2Form:
    return Epsd2Form(
        "kalag-ga",
        8,
        0.2,
        (
            FormTag(
                "kalag-ga\\abs", 1, (FormTagCode("abs", "absolutive", "absolutive"),)
            ),
            FormTag("kalag-ga\\eE", 0, (FormTagCode("eE"),)),
        ),
    )


def attinger_form() -> AttingerForm:
    return AttingerForm(
        "lu-gal",
        True,
        "ELA 12",
        "de ta:",
        "ta",
        (PartNoteCall("spelling", 2, 1083), PartNoteCall("attestations", 3, 1084)),
    )


PERIODS = (
    AttestationPeriod("Ur III", ("Ur III",), True),
    AttestationPeriod("Lagash II", ("Lagash II", "Lagaš II"), True),
    AttestationPeriod("Early Dynastic", ("Early Dynastic",), False),
)

NOTE = AttingerNote(
    "att-note-1083",
    1083,
    "definition",
    MarkedText("Voir ZA 85.", (HeadwordMark(5, 7, "i"),)),
)
HEADWORD_NOTE_CALLS = (NoteCall(5, 1083),)


def _sense(number: int, gloss: str) -> Sense:
    return Sense(
        number,
        "Litt. ",
        gloss,
        True,
        " (nuage)",
        "; ",
        "to surpass",
        (PartNoteCall("context", 1, 1083),),
        (PartMark("gloss", 0, 3, "i"),),
    )


def _attestation() -> TreeAttestation:
    return TreeAttestation(
        "",
        "InDesc.",
        " 402",
        " y",
        ", ",
        "etcsl",
        "1.4.1",
        "att-comp-0182",
        "att-abbr-0097",
        (PartNoteCall("passage", 2, 1083),),
        (PartMark("work", 0, 2, "i"),),
    )


def meanings() -> tuple:
    group = SenseGroup(
        (_sense(0, "être au-dessus"), _sense(1, "déborder")), (_attestation(),)
    )
    return (
        Division(
            "intransitive",
            "(I) Intrans. ",
            (group,),
            (NoteCall(1, 1083),),
            (HeadwordMark(0, 3, "i"),),
        ),
        Division("", "", (SenseGroup((_sense(0, "multiplier"),)),)),
    )


WORKS = (
    Work(
        "SP",
        "Sumerian Proverbs",
        MarkedText("ETCSL 6.1.1-6.1.28.", (HeadwordMark(0, 5, "sup"),)),
        "att-comp-0414",
        "att-abbr-0212",
        "6.1.1",
    ),
    Work("Alster Wisdom", "", MarkedText("B. Alster, Wisdom (2005).")),
)


def printed_rendering() -> PrintedRendering:
    return PrintedRendering(
        spelling="u₄ … diri-g",
        cuneiform=("𒌓𒋛𒀀",),
        complete=True,
        parts=(
            RenderedPart("u₄", ("𒌓",)),
            RenderedPart(" … "),
            RenderedPart("diri-g", ("𒋛𒀀",)),
        ),
        sign_lists=("ebl",),
    )


def compound_link(id_: str, citation_form: str) -> CompoundLink:
    return CompoundLink(id_, citation_form, "", "", printed_rendering(), meanings())
