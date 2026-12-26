import pytest

from backend.rank import rank_icon_url, rank_label


@pytest.mark.parametrize(
    "rank_tier, leaderboard_rank, label",
    [
        (12, None, "Herald 2"),
        (53, None, "Legend 3"),
        (61, None, "Ancient 1"),
        (73, None, "Divine 3"),
        (80, None, "Immortal"),
        (80, 500, "Immortal #500"),
        (None, None, "Не откалиброван"),
        (None, 500, "Не откалиброван"),
        (0, None, "Не откалиброван"),
        (10, None, "Не откалиброван"),
        ("53", None, "Не откалиброван"),
        (True, None, "Не откалиброван"),
    ],
)
def test_rank_label(rank_tier, leaderboard_rank, label):
    assert rank_label(rank_tier, leaderboard_rank) == label


@pytest.mark.parametrize(
    "rank_tier, suffix",
    [
        (12, "rank_icon_1.png"),
        (53, "rank_icon_5.png"),
        (73, "rank_icon_7.png"),
        (80, "rank_icon_8.png"),
    ],
)
def test_rank_icon_url(rank_tier, suffix):
    assert rank_icon_url(rank_tier).endswith(suffix)


@pytest.mark.parametrize("rank_tier", [None, 0, 10, "53", True])
def test_rank_icon_url_uncalibrated(rank_tier):
    assert rank_icon_url(rank_tier) is None
