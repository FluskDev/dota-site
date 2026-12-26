import math

import pytest

from dotarating.rating import (
    _team_stats,
    calculate_site_rating,
    confidence_for,
    glicko_update,
    rank_info,
    seed,
)


def make_match(
    match_id,
    radiant_win=True,
    target_account_id=1061867570,
    rank_tier=53,
    player_count=10,
):
    players = []
    accounts = [target_account_id] + [900000000 + i for i in range(1, 20)]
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


def test_seed_examples():
    assert seed(12) == 231
    assert seed(53) == 3465
    assert seed(61) == 3927
    assert seed(73) == 5120
    assert seed(80) == 5620
    assert seed(None) == 2500
    assert seed(0) == 2500


def test_rank_info_legend():
    info = rank_info(53)
    assert info["rank_tier"] == 53
    assert info["medal"] == "Legend"
    assert info["stars"] == 3
    assert info["label"] == "Legend 3"
    assert info["icon_url"].endswith("rank_icon_5.png")


def test_rank_info_uncalibrated():
    info = rank_info(None)
    assert info["rank_tier"] is None
    assert info["medal"] is None
    assert info["stars"] == 0
    assert info["label"] == "Не откалиброван"
    assert info["icon_url"] is None


def test_rank_info_immortal():
    info = rank_info(80, leaderboard_rank=123)
    assert info["medal"] == "Immortal"
    assert info["label"] == "Immortal"
    assert info["icon_url"].endswith("rank_icon_8.png")
    assert info["leaderboard_rank"] == 123


def test_glicko_equal_ratings_win():
    new_rating, new_rd = glicko_update(3500, 100, 3500, 100, 1.0)
    assert new_rating == pytest.approx(3525.5, abs=0.2)
    assert new_rd == 100


def test_glicko_equal_ratings_loss():
    new_rating, new_rd = glicko_update(3500, 100, 3500, 100, 0.0)
    assert new_rating == pytest.approx(3474.5, abs=0.2)
    assert new_rd == 100


def test_team_update_sum_is_zero():
    states = {}
    players = []
    for index in range(10):
        account_id = 1000 + index
        states[account_id] = [3500.0, 100.0]
        players.append({"account_id": account_id, "player_slot": index if index < 5 else 128 + index - 5})
    radiant = players[:5]
    dire = players[5:]
    radiant_avg, radiant_rd = _team_stats(radiant, states)
    dire_avg, dire_rd = _team_stats(dire, states)
    total_delta = 0.0
    for player in radiant:
        rating, rd = states[player["account_id"]]
        updated, _ = glicko_update(rating, rd, dire_avg, dire_rd, 1.0)
        total_delta += updated - rating
    for player in dire:
        rating, rd = states[player["account_id"]]
        updated, _ = glicko_update(rating, rd, radiant_avg, radiant_rd, 0.0)
        total_delta += updated - rating
    assert total_delta == pytest.approx(0.0, abs=1e-9)


def test_rating_on_synthetic_matches():
    details = [make_match(1, radiant_win=True), make_match(2, radiant_win=False)]
    result = calculate_site_rating(details, 1061867570, 53)
    assert isinstance(result["value"], int)
    assert result["is_estimate"] is True
    assert result["matches_used"] == 2
    assert result["confidence"] == "low"
    assert result["anchor_rating"] == 3465
    assert result["delta_from_anchor"] == result["value"] - 3465
    assert 3400 <= result["value"] <= 3500


def test_rating_skips_incomplete_matches():
    details = [
        make_match(1, player_count=9),
        make_match(2, radiant_win=True),
        make_match(3, radiant_win=None),
    ]
    result = calculate_site_rating(details, 1061867570, 53)
    assert result["matches_used"] == 1
    assert isinstance(result["value"], int)


def test_rating_without_medal_is_none():
    details = [make_match(1, rank_tier=None)]
    result = calculate_site_rating(details, 1061867570, None)
    assert result["value"] is None
    assert result["confidence"] == "none"
    assert "медал" in result["note"].lower()


def test_rating_without_matches_is_none():
    result = calculate_site_rating([], 1061867570, 53)
    assert result["value"] is None
    assert result["confidence"] == "none"
    assert result["note"]


def test_confidence_levels():
    assert confidence_for(0) == "none"
    assert confidence_for(1) == "low"
    assert confidence_for(19) == "low"
    assert confidence_for(20) == "medium"
    assert confidence_for(59) == "medium"
    assert confidence_for(60) == "high"
