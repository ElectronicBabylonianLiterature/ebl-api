import pytest

from ebl.fragmentarium.domain.fragment_external_numbers import ExternalNumbers
from ebl.tests.factories.fragment import FragmentFactory


@pytest.mark.parametrize(
    "number",
    [
        "cdli_number",
        "bm_id_number",
        "archibab_number",
        "bdtns_number",
        "ur_online_number",
        "hilprecht_jena_number",
        "hilprecht_heidelberg_number",
        "achemenet_number",
        "alalah_hpm_number",
        "ark_number",
        "ashmolean_number",
        "australianinstituteofarchaeology_number",
        "cambridge_maa_number",
        "chicago_isac_number",
        "digitale_keilschrift_bibliothek_number",
        "dublin_tcd_number",
        "etcsri_number",
        "harvard_ham_number",
        "kelsey_number",
        "louvre_number",
        "metropolitan_number",
        "nabucco_number",
        "ontario_number",
        "philadelphia_number",
        "pierpont_morgan_number",
        "rsti_number",
        "sketchfab_number",
        "spurlock_number",
        "yale_peabody_number",
        "mdz_number",
        "deutsches_museum_number",
        "smaek_number",
    ],
)
def test_external_number(number: str) -> None:
    external_numbers = ExternalNumbers(**{number: "test-42"})
    fragment = FragmentFactory.build(external_numbers=external_numbers)

    assert getattr(fragment, number) == "test-42"


def test_external_numbers() -> None:
    external_numbers = ExternalNumbers(
        cdli_number="P000002",
        bm_id_number="W_1848-0720-117",
        archibab_number="T16607",
        bdtns_number="169675",
        rsti_number="b57789ab-d923-4c7e-9905-d5f0129d2797",
        chicago_isac_number="13472a2e-8a5e-4ad7-a000-e2bebe7bc25e",
        ur_online_number="234",
        hilprecht_jena_number="30813",
        hilprecht_heidelberg_number="1116431",
        metropolitan_number="321966",
        pierpont_morgan_number="84200",
        louvre_number="cl010167094",
        ontario_number="385053",
        kelsey_number="0000.08.9402",
        harvard_ham_number="292034",
        etcsri_number="E2026-0014",
        sketchfab_number="d3217c4ed5f44f5c8267d4c3c97cfd7b",
        ark_number="13960/t5bd4577h",
        dublin_tcd_number="9019sc678",
        cambridge_maa_number="457838",
        ashmolean_number="764697",
        alalah_hpm_number="AlT 322",
        australianinstituteofarchaeology_number="aLoXiBERZm",
        philadelphia_number="452619",
        achemenet_number="1668744",
        nabucco_number="2259",
        digitale_keilschrift_bibliothek_number="P_ID=279&Z_CHK=40422",
        yale_peabody_number="BC.001863",
        mdz_number="bsb00012887",
        deutsches_museum_number="60639",
        smaek_number="relief-architektur-5274",
        babmed_numbers=("AMT/AMT1_1", "BAM-5/BAM-5_-494"),
    )
    fragment = FragmentFactory.build(external_numbers=external_numbers)
    assert fragment.external_numbers == external_numbers


def test_babmed_numbers() -> None:
    babmed_numbers = ("AMT-2/AMT-73-1", "AMT-2/AMT-74-1")
    fragment = FragmentFactory.build(
        external_numbers=ExternalNumbers(babmed_numbers=babmed_numbers)
    )

    assert fragment.babmed_numbers == babmed_numbers
