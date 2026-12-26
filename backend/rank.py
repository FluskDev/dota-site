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
UNCALIBRATED_LABEL = "Не откалиброван"


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def normalize_rank_tier(rank_tier):
    if not _is_int(rank_tier) or rank_tier < 11:
        return None
    return rank_tier


def normalize_leaderboard_rank(leaderboard_rank):
    if not _is_int(leaderboard_rank) or leaderboard_rank <= 0:
        return None
    return leaderboard_rank


def rank_label(rank_tier, leaderboard_rank=None):
    tier = normalize_rank_tier(rank_tier)
    if tier is None:
        return UNCALIBRATED_LABEL
    medal = tier // 10
    stars = tier % 10
    if medal >= 8:
        label = "Immortal"
        position = normalize_leaderboard_rank(leaderboard_rank)
        if position is not None:
            label = f"{label} #{position}"
        return label
    name = MEDAL_NAMES.get(medal)
    if name is None:
        return UNCALIBRATED_LABEL
    return f"{name} {stars}"


def rank_icon_url(rank_tier):
    tier = normalize_rank_tier(rank_tier)
    if tier is None:
        return None
    medal = tier // 10
    if 1 <= medal <= 8:
        return RANK_ICON_URL.format(medal=medal)
    return None
