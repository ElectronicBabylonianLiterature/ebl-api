import pytest
import falcon
from falcon import testing

from ebl.context import Context
from ebl.tests.signs.mes_zl_kap2_data import (
    ANHANG_EARLIER,
    ANHANG_LATER,
    ANHANG_SIGN,
    OTHER_ANHANG_SIGN,
)
from ebl.tests.signs.test_mes_zl_kap2_route import (
    BASE_SCOPES,
    client_with_scopes,
    entries_json,
    get,
    sign,
)
from ebl.transliteration.application.sign_repository import SignRepository
from ebl.transliteration.domain.sign import SignListRecord


@pytest.fixture
def editor_client(context: Context) -> testing.TestClient:
    return client_with_scopes(context, f"{BASE_SCOPES} read:meszl-kap2")


@pytest.fixture
def client_without_kap2_scope(context: Context) -> testing.TestClient:
    return client_with_scopes(context, BASE_SCOPES)


@pytest.mark.usefixtures("mes_zl_kap2_entries")
def test_returns_the_paragraphs_naming_the_sign_in_page_order(
    editor_client: testing.TestClient, sign_repository: SignRepository
) -> None:
    sign_repository.create(sign(ANHANG_SIGN, SignListRecord("MZL", "580")))
    result = get(editor_client, f"/signs/{ANHANG_SIGN}/meszl-anhang2")
    assert result.status == falcon.HTTP_OK
    assert result.json == entries_json(ANHANG_EARLIER, ANHANG_LATER)
    assert result.headers["Cache-Control"] == "private, no-store"


@pytest.mark.usefixtures("mes_zl_kap2_entries")
def test_sign_without_mes_zl_number(
    editor_client: testing.TestClient, sign_repository: SignRepository
) -> None:
    sign_repository.create(sign(OTHER_ANHANG_SIGN, SignListRecord("ABZ", "1")))
    result = get(editor_client, f"/signs/{OTHER_ANHANG_SIGN}/meszl-anhang2")
    assert result.status == falcon.HTTP_OK
    assert result.json == entries_json(ANHANG_LATER)


@pytest.mark.usefixtures("mes_zl_kap2_entries")
def test_leaves_out_the_mes_zl_entries(
    editor_client: testing.TestClient, sign_repository: SignRepository
) -> None:
    sign_repository.create(sign("ŠE", SignListRecord("MZL", "579")))
    result = get(editor_client, "/signs/ŠE/meszl-anhang2")
    assert result.status == falcon.HTTP_OK
    assert result.json == []


def test_unknown_sign(editor_client: testing.TestClient) -> None:
    result = get(editor_client, "/signs/NOSUCH/meszl-anhang2")
    assert result.status == falcon.HTTP_NOT_FOUND


@pytest.mark.usefixtures("mes_zl_kap2_entries")
def test_requires_the_scope(
    client_without_kap2_scope: testing.TestClient, sign_repository: SignRepository
) -> None:
    sign_repository.create(sign(OTHER_ANHANG_SIGN))
    result = get(client_without_kap2_scope, f"/signs/{OTHER_ANHANG_SIGN}/meszl-anhang2")
    assert result.status == falcon.HTTP_FORBIDDEN
    assert ANHANG_LATER.text not in result.text
    assert "Cache-Control" not in result.headers


def test_checks_the_scope_before_the_sign(
    client_without_kap2_scope: testing.TestClient,
) -> None:
    result = get(client_without_kap2_scope, "/signs/NOSUCH/meszl-anhang2")
    assert result.status == falcon.HTTP_FORBIDDEN


def test_refuses_guests(guest_client: testing.TestClient) -> None:
    result = get(guest_client, "/signs/NOSUCH/meszl-anhang2")
    assert result.status == falcon.HTTP_FORBIDDEN
