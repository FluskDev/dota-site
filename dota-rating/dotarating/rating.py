import math

Q = math.log(10) / 400
UNKNOWN_ACCOUNT_ID = 4294967295

MEDAL_NAMES = {
    1: "Herald",
    2: "Guardian",
    3: "Crusader",
    4: "Archon",
    5: "Legend",
    6: "Ancient",
    7: "Divine",
    8: "Immortal",
}
RANK_ICON_URL = "https://www.opendota.com/assets/images/dota2/rank_icons/rank_icon_{medal}.png"
DEFAULT_UNRANKED_SEED = 2500
DEFAULT_UNRANKED_RD = 350
RANKED_RD = 100
MIN_RD = 100
NOTE_BASE = "Оценка по последним рейтинговым матчам. Не является MMR из Dota 2."


def seed(rank_tier):
    if rank_tier is None or not isinstance(rank_tier, int) or rank_tier < 11:
        return DEFAULT_UNRANKED_SEED
    medal = rank_tier // 10
    star = rank_tier % 10
    if medal <= 6:
        return 77 + 154 * ((medal - 1) * 5 + (star - 1))
    if medal == 7:
        return 4720 + 200 * (star - 1)
    return 5620


def rank_info(rank_tier, leaderboard_rank=None):
    rank_tier = rank_tier if isinstance(rank_tier, int) and not isinstance(rank_tier, bool) else None
    if not rank_tier or rank_tier < 11:
        return {
            "rank_tier": rank_tier if rank_tier else None,
            "medal": None,
            "stars": 0,
            "label": "Не откалиброван",
            "icon_url": None,
            "leaderboard_rank": leaderboard_rank,
            "is_official_medal": True,
        }
    medal = rank_tier // 10
    stars = rank_tier % 10
    name = MEDAL_NAMES.get(medal)
    if medal >= 8:
        label = "Immortal"
    elif name:
        label = f"{name} {stars}"
    else:
        label = "Не откалиброван"
    icon_url = RANK_ICON_URL.format(medal=medal) if 1 <= medal <= 8 else None
    return {
        "rank_tier": rank_tier,
        "medal": name,
        "stars": stars,
        "label": label,
        "icon_url": icon_url,
        "leaderboard_rank": leaderboard_rank,
        "is_official_medal": True,
    }


def g(rd):
    return 1.0 / math.sqrt(1.0 + 3.0 * Q * Q * rd * rd / (math.pi ** 2))


def expected_score(rating, opponent_rating, opponent_rd):
    return 1.0 / (1.0 + 10.0 ** (-g(opponent_rd) * (rating - opponent_rating) / 400.0))


def glicko_update(rating, rd, opponent_rating, opponent_rd, score):
    expected = expected_score(rating, opponent_rating, opponent_rd)
    g_opp = g(opponent_rd)
    inv_d2 = Q * Q * g_opp * g_opp * expected * (1.0 - expected)
    inv_rd2 = 1.0 / (rd * rd)
    delta = (Q / (inv_rd2 + inv_d2)) * g_opp * (score - expected)
    new_rd = max(MIN_RD, math.sqrt(1.0 / (inv_rd2 + inv_d2)))
    return rating + delta, new_rd


def _initial_state(rank_tier):
    if isinstance(rank_tier, int) and not isinstance(rank_tier, bool) and rank_tier >= 11:
        return seed(rank_tier), RANKED_RD
    return DEFAULT_UNRANKED_SEED, DEFAULT_UNRANKED_RD


def _valid_players(match):
    players = match.get("players")
    if not isinstance(players, list):
        return []
    valid = []
    for player in players:
        if not isinstance(player, dict):
            continue
        account_id = player.get("account_id")
        if isinstance(account_id, bool) or not isinstance(account_id, int):
            continue
        if account_id <= 0 or account_id == UNKNOWN_ACCOUNT_ID:
            continue
        if isinstance(player.get("player_slot"), bool) or not isinstance(
            player.get("player_slot"), int
        ):
            continue
        valid.append(player)
    return valid


def _team_stats(players, states):
    ratings = [states[p["account_id"]][0] for p in players]
    rds = [states[p["account_id"]][1] for p in players]
    average = sum(ratings) / len(ratings)
    team_rd = math.sqrt(sum(rd * rd for rd in rds) / len(rds))
    return average, team_rd


def confidence_for(matches_used):
    if matches_used == 0:
        return "none"
    if matches_used < 20:
        return "low"
    if matches_used < 60:
        return "medium"
    return "high"


def calculate_site_rating(match_details, target_account_id, target_rank_tier):
    """Calculate Glicko-1 rating from match details ordered from oldest to newest."""
    states = {}
    matches_used = 0

    for match in match_details:
        if not isinstance(match, dict):
            continue
        players = _valid_players(match)
        if len(players) < 10:
            continue
        radiant_win = match.get("radiant_win")
        if not isinstance(radiant_win, bool):
            continue
        if not any(p["account_id"] == target_account_id for p in players):
            continue
        radiant = [p for p in players if p["player_slot"] < 128]
        dire = [p for p in players if p["player_slot"] >= 128]
        if not radiant or not dire:
            continue

        for player in players:
            account_id = player["account_id"]
            if account_id in states:
                continue
            match_rank_tier = player.get("rank_tier")
            if (
                account_id == target_account_id
                and not (isinstance(match_rank_tier, int) and match_rank_tier >= 11)
                and isinstance(target_rank_tier, int)
                and target_rank_tier >= 11
            ):
                match_rank_tier = target_rank_tier
            rating, rd = _initial_state(match_rank_tier)
            states[account_id] = [rating, rd]

        radiant_avg, radiant_rd = _team_stats(radiant, states)
        dire_avg, dire_rd = _team_stats(dire, states)

        updates = {}
        for player in radiant:
            rating, rd = states[player["account_id"]]
            score = 1.0 if radiant_win else 0.0
            updates[player["account_id"]] = glicko_update(
                rating, rd, dire_avg, dire_rd, score
            )
        for player in dire:
            rating, rd = states[player["account_id"]]
            score = 0.0 if radiant_win else 1.0
            updates[player["account_id"]] = glicko_update(
                rating, rd, radiant_avg, radiant_rd, score
            )
        for account_id, (rating, rd) in updates.items():
            states[account_id] = [rating, rd]
        matches_used += 1

    has_medal = (
        isinstance(target_rank_tier, int)
        and not isinstance(target_rank_tier, bool)
        and target_rank_tier >= 11
    )
    confidence = confidence_for(matches_used)
    anchor = seed(target_rank_tier) if has_medal else None

    if not has_medal:
        return {
            "value": None,
            "label": "Рейтинг сайта",
            "is_estimate": True,
            "matches_used": matches_used,
            "anchor_rating": anchor,
            "delta_from_anchor": None,
            "confidence": "none",
            "note": (
                "У игрока нет медали, поэтому рейтинг сайта не рассчитывается. "
                "Не является MMR из Dota 2."
            ),
        }
    if matches_used == 0 or target_account_id not in states:
        return {
            "value": None,
            "label": "Рейтинг сайта",
            "is_estimate": True,
            "matches_used": matches_used,
            "anchor_rating": anchor,
            "delta_from_anchor": None,
            "confidence": "none",
            "note": (
                "Не найдено подходящих рейтинговых матчей для расчёта. "
                "Не является MMR из Dota 2."
            ),
        }

    value = int(round(states[target_account_id][0]))
    return {
        "value": value,
        "label": "Рейтинг сайта",
        "is_estimate": True,
        "matches_used": matches_used,
        "anchor_rating": anchor,
        "delta_from_anchor": value - anchor,
        "confidence": confidence,
        "note": NOTE_BASE,
    }
