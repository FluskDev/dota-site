import os

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_LIVE_TESTS") != "1",
    reason="set RUN_LIVE_TESTS=1 to run live OpenDota test",
)


def test_live_account_1061867570(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "live.db"))
    from fastapi.testclient import TestClient

    import app as app_module

    client = TestClient(app_module.create_app())
    response = client.get("/api/profile/1061867570")
    assert response.status_code == 200
    data = response.json()
    assert data["rank"]["label"] == "Legend 3"
    assert data["rank"]["icon_url"].endswith("rank_icon_5.png")
    assert 2500 <= data["site_rating"]["value"] <= 4500
    assert data["site_rating"]["matches_used"] >= 20
    assert "computed_mmr" not in response.text
