from pathlib import Path

import pytest
import yaml


ROOT = Path(__file__).resolve().parents[3]


@pytest.mark.parametrize(
    "filename", ["docker-compose.yml", "docker-compose-api-only.yml"]
)
def test_compose_forwards_the_media_flag(filename: str) -> None:
    config = yaml.safe_load((ROOT / filename).read_text())
    environment = config["services"]["api"]["environment"]
    assert "MEDIA_API_ENABLED" in environment
    assert "LEGACY_PHOTOS_ENABLED" not in environment


def test_replica_overlay_waits_for_an_authenticated_writable_primary() -> None:
    config = yaml.safe_load((ROOT / "docker-compose-replica.yml").read_text())
    services = config["services"]
    assert services["api"]["depends_on"]["mongo"]["condition"] == "service_healthy"
    mongo = services["mongo"]
    assert mongo["volumes"] == ["ebl-replica:/data/db"]
    assert "--replSet ebl-dev" in mongo["entrypoint"][-1]
    assert "--keyFile" in mongo["entrypoint"][-1]
    check = mongo["healthcheck"]["test"][-1]
    assert "admin.auth" in check
    assert "rs.initiate" in check
    assert "isWritablePrimary" in check
