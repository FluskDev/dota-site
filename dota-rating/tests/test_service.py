import json

import pytest

from dotarating.client import InvalidTargetError, PlayerNotFoundError, UpstreamError
from dotarating.service import CalculationTimeoutError, Service

TARGET = 1061867570
STEAM_ID = "76561199022133298"


def make_player(rank_tier=53):
    return {
        "profile": {
            "account_id": TARGET,
            "personaname": "Flusk",
            "avatarfull": "https://avatars.steamstatic.com/example_full.jpg",
            "profileurl": f"https://steamcommunity.com/profiles/{STEAM_ID}/",
            "loccountrycode": "RU",
        },
        "rank_tier": rank_tier,
        "leaderboard_rank": None,
        "computed_mmr": 4403.1,
    }


def make_match_detail(match_id, radiant_win=True, rank_tier=53, player_count=10):
    players = []
    accounts = [TARGET] + [900000000 + i for i in range(1, 20)]
    for index in range(player_count):
        slot = index if index < 5 else 128 + (index - 5)
        players.append(
            {
                "account_id": accounts[index],
                "player_slot": slot,
                "hero_id": 1 + index,
                "rank_tier": rank_tier,
            }
        )
    return {
        "match_id": match_id,
        "radiant_win": radiant_win,
        "duration": 2400,
        "start_time": 1700000000 + match_id,
        "lobby_type": 7,
        "game_mode": 22,
        "players": players,
    }


class FakeClient:
    def __init__(self):
        self.player = make_player()
        self.wl = {"win": 535, "lose": 508}
        self.matches = [
            {"match_id": 1, "lobby_type": 7, "game_mode": 22, "start_time": 100},
            {"match_id": 2, "lobby_type": 0, "game_mode": 22, "start_time": 101},
            {"match_id": 3, "lobby_type": 7, "game_mode": 23, "start_time": 102},
            {"match_id": 4, "lobby_type": 7, "game_mode": 22, "start_time": 103},
            {"match_id": 5, "lobby_type": 7, "game_mode": 22, "start_time": 104},
            {"match_id": 1, "lobby_type": 7, "game_mode": 22, "start_time": 100},
            {"match_id": 6, "lobby_type": 7, "game_mode": 22, "start_time": 105},
        ]
        self.details = {
            1: make_match_detail(1, radiant_win=True),
            2: make_match_detail(2, radiant_win=True),
            3: make_match_detail(3, radiant_win=True),
            4: make_match_detail(4, radiant_win=False),
            5: make_match_detail(5, radiant_win=True, player_count=9),
            6: make_match_detail(6, radiant_win=True),
        }
        self.calls = []
        self.errors = {}

    def _maybe_raise(self, name):
        if name in self.errors:
            raise self.errors[name]

    def get_player(self, account_id):
        self.calls.append(("player", account_id))
        self._maybe_raise("get_player")
        return self.player

    def get_wl(self, account_id):
        self.calls.append(("wl", account_id))
        self._maybe_raise("get_wl")
        return self.wl

    def get_matches(self, account_id, limit=100):
        self.calls.append(("matches", account_id))
        self._maybe_raise("get_matches")
        return self.matches

    def get_match(self, match_id):
        self.calls.append(("match", match_id))
        self._maybe_raise("get_match")
        return self.details.get(match_id)


def make_service(tmp_path, client=None, ttl=3600, clock=None):
    return Service(
        client=client or FakeClient(),
        db_path=tmp_path / "test.db",
        ttl_seconds=ttl,
        clock=clock or (lambda: 0.0),
        max_calc_seconds=300,
    )


def test_response_shape_and_filtering(tmp_path):
    client = FakeClient()
    service = make_service(tmp_path, client)
    result = service.get_profile(f"https://www.dotabuff.com/players/{TARGET}")

    assert result["source"] == "own-glicko-v1"
    assert result["account_id"] == TARGET
    assert result["dotabuff_url"] == f"https://ru.dotabuff.com/players/{TARGET}"
    assert result["profile"]["nickname"] == "Flusk"
    assert result["profile"]["country"] == "ru"
    assert result["rank"]["label"] == "Legend 3"
    assert result["rank"]["icon_url"].endswith("rank_icon_5.png")

    rating = result["site_rating"]
    assert isinstance(rating["value"], int)
    assert rating["is_estimate"] is True
    assert rating["matches_used"] == 3
    assert rating["confidence"] == "low"

    assert result["matches"] == {
        "total": 1043,
        "wins": 535,
        "losses": 508,
        "winrate": 51.3,
    }

    text = json.dumps(result)
    assert "computed_mmr" not in text
    assert "mmr_estimate" not in text
    matched = [m for call, m in client.calls if call == "match"]
    assert sorted(matched) == [1, 4, 5, 6]


def test_second_call_uses_cache_without_network(tmp_path):
    client = FakeClient()
    service = make_service(tmp_path, client)
    service.get_profile(str(TARGET))
    calls_after_first = list(client.calls)
    second = service.get_profile(str(TARGET))
    assert client.calls == calls_after_first
    assert second["account_id"] == TARGET


def test_expired_profile_cache_reuses_match_cache(tmp_path):
    client = FakeClient()
    service = make_service(tmp_path, client, ttl=0)
    service.get_profile(str(TARGET))
    match_calls_before = [c for c in client.calls if c[0] == "match"]
    service.get_profile(str(TARGET))
    match_calls_after = [c for c in client.calls if c[0] == "match"]
    assert match_calls_after == match_calls_before
    assert ("player", TARGET) in client.calls[3:]


def test_invalid_target_raises(tmp_path):
    service = make_service(tmp_path)
    with pytest.raises(InvalidTargetError):
        service.get_profile("not a target")


def test_player_not_found_propagates(tmp_path):
    client = FakeClient()
    client.errors["get_player"] = PlayerNotFoundError("no player")
    service = make_service(tmp_path, client)
    with pytest.raises(PlayerNotFoundError):
        service.get_profile(str(TARGET))


def test_upstream_error_propagates(tmp_path):
    client = FakeClient()
    client.errors["get_matches"] = UpstreamError("down")
    service = make_service(tmp_path, client)
    with pytest.raises(UpstreamError):
        service.get_profile(str(TARGET))


def test_calculation_timeout(tmp_path):
    ticks = iter([0.0, 301.0, 301.0, 301.0, 301.0, 301.0])
    client = FakeClient()
    service = make_service(tmp_path, client, clock=lambda: next(ticks))
    with pytest.raises(CalculationTimeoutError):
        service.get_profile(str(TARGET))


def test_uncalibrated_player_returns_none_rating(tmp_path):
    client = FakeClient()
    client.player = make_player(rank_tier=None)
    for detail in client.details.values():
        for player in detail["players"]:
            player["rank_tier"] = None
    service = make_service(tmp_path, client)
    result = service.get_profile(str(TARGET))
    assert result["rank"]["label"] == "Не откалиброван"
    assert result["rank"]["icon_url"] is None
    assert result["site_rating"]["value"] is None
    assert result["site_rating"]["confidence"] == "none"
    assert result["site_rating"]["note"]
