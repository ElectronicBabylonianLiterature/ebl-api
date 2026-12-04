from ebl.signs.domain.mes_zl_kap2 import MesZlKap2Entry

FIRST = MesZlKap2Entry("579", "579\tFirst entry.")
SECOND = MesZlKap2Entry("580", "580\tSecond entry.")
PRIMED = MesZlKap2Entry("214′", "214′\tPrimed entry.")
SHARED = MesZlKap2Entry("115", "115\tShared entry.")
ANHANG_LATER = MesZlKap2Entry(
    "2. Anhang p1080 n35104", "2. Anhang:\np1080 n35104) Later paragraph."
)
ANHANG_EARLIER = MesZlKap2Entry(
    "2. Anhang p999 n1", "2. Anhang:\np999 n1) Earlier paragraph."
)

ANHANG_SIGN = "KAxANHANG"
OTHER_ANHANG_SIGN = "LAGABxANHANG"

ALIASES = {SHARED.number: ["115a", "115b"]}
SIGNS = {
    ANHANG_LATER.number: [ANHANG_SIGN, OTHER_ANHANG_SIGN],
    ANHANG_EARLIER.number: [ANHANG_SIGN],
}

DOCUMENTS = [
    *(
        {
            "_id": entry.number,
            "text": entry.text,
            "aliases": ALIASES.get(entry.number, []),
        }
        for entry in (FIRST, SECOND, PRIMED, SHARED)
    ),
    *(
        {
            "_id": entry.number,
            "text": entry.text,
            "aliases": [],
            "signs": SIGNS[entry.number],
        }
        for entry in (ANHANG_LATER, ANHANG_EARLIER)
    ),
]
