from fastapi.testclient import TestClient

import app as app_module
from dotarating.client import InvalidTargetError, PlayerNotFoundError, UpstreamError
from dotarating.service import CalculationTimeoutError


class StubService:
    def __init__(self):
        self.mode = "ok"

    def get_profile(self, target):
        if self.mode == "invalid":
            raise InvalidTargetError("bad target")
        if self.mode == "not_found":
            raise PlayerNotFoundError("no player")
        if self.mode == "upstream":
            raise UpstreamError("OpenDota down")
        if self.mode == "timeout":
            raise CalculationTimeoutError("too slow")
        return {"account_id": 1, "echo": target}


def make_client():
    stub = StubService()
    return TestClient(app_module.create_app(service=stub)), stub


def test_healthz():
    client, _ = make_client()
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"ok": True}


def test_demo_page():
    client, _ = make_client()
    response = client.get("/")
    assert response.status_code == 200
    assert "Рейтинг сайта" in response.text
    assert "а не MMR из Dota 2" in response.text


def test_profile_by_target_and_id():
    client, _ = make_client()
    assert client.get("/api/profile", params={"target": "1061867570"}).json()["echo"] == "1061867570"
    assert client.get("/api/profile/1061867570").json()["echo"] == "1061867570"


def test_missing_target_is_invalid():
    client, stub = make_client()
    stub.mode = "invalid"
    response = client.get("/api/profile", params={"target": ""})
    assert response.status_code == 400
    body = response.json()
    assert body["error"]["code"] == "invalid_target"


def test_error_mappings():
    client, stub = make_client()
    cases = [
        ("not_found", 404, "player_not_found"),
        ("upstream", 502, "upstream_error"),
        ("timeout", 504, "timeout"),
    ]
    for mode, status, code in cases:
        stub.mode = mode
        response = client.get("/api/profile/1")
        assert response.status_code == status
        assert response.json()["error"]["code"] == code


def test_cors_allows_any_origin():
    client, _ = make_client()
    response = client.get("/api/profile/1", headers={"Origin": "https://example.com"})
    assert response.headers.get("access-control-allow-origin") == "*"


def test_unknown_route_is_json_error():
    client, _ = make_client()
    response = client.get("/api/profile/1/unknown")
    assert response.status_code == 404
