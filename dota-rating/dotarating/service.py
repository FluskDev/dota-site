import os
import time
from pathlib import Path

from dotarating.client import (
    InvalidTargetError,
    OpenDotaClient,
    PlayerNotFoundError,
    UpstreamError,
    parse_target,
)
from dotarating.rating import calculate_site_rating, rank_info
from dotarating.store import Store

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "dota_rating.db"
DEFAULT_CACHE_TTL_SECONDS = 21600
DEFAULT_MATCH_WINDOW = 100
MAX_MATCH_WINDOW = 100
DEFAULT_MAX_CALC_SECONDS = 300
RANKED_LOBBY_TYPE = 7
TURBO_GAME_MODE = 23


class CalculationTimeoutError(Exception):
    """Rating calculation took longer than allowed."""


def _env_int(name, default):
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw.strip())
    except ValueError:
        return default


class Service:
    def __init__(
        self,
        client=None,
        store=None,
        db_path=None,
        ttl_seconds=None,
        match_window=None,
        max_calc_seconds=None,
        clock=time.monotonic,
    ):
        if db_path is None:
            db_path = os.environ.get("DB_PATH") or DEFAULT_DB_PATH
        self._clock = clock
        self._client = client or OpenDotaClient()
        self._store = store if store is not None else Store(db_path)
        if ttl_seconds is None:
            ttl_seconds = _env_int("CACHE_TTL_SECONDS", DEFAULT_CACHE_TTL_SECONDS)
        if match_window is None:
            match_window = _env_int("MATCH_WINDOW", DEFAULT_MATCH_WINDOW)
        match_window = max(1, min(MAX_MATCH_WINDOW, int(match_window)))
        if max_calc_seconds is None:
            max_calc_seconds = _env_int("CALC_TIMEOUT_SECONDS", DEFAULT_MAX_CALC_SECONDS)
        self._ttl_seconds = int(ttl_seconds)
        self._match_window = match_window
        self._max_calc_seconds = float(max_calc_seconds)

    def _check_deadline(self, deadline):
        if self._clock() > deadline:
            raise CalculationTimeoutError("Расчёт занял слишком много времени")

    @staticmethod
    def _ranked_candidates(raw_matches):
        seen = set()
        candidates = []
        for match in raw_matches:
            match_id = match.get("match_id")
            if not isinstance(match_id, int) or isinstance(match_id, bool):
                continue
            if match_id in seen:
                continue
            if match.get("lobby_type") != RANKED_LOBBY_TYPE:
                continue
            if match.get("game_mode") == TURBO_GAME_MODE:
                continue
            start_time = match.get("start_time")
            if isinstance(start_time, bool) or not isinstance(start_time, (int, float)):
                continue
            seen.add(match_id)
            candidates.append(match)
        candidates.sort(key=lambda item: item["start_time"])
        return candidates

    def get_profile(self, target):
        account_id = parse_target(target)
        cached = self._store.get_fresh_profile(account_id, self._ttl_seconds)
        if cached is not None:
            return cached

        deadline = self._clock() + self._max_calc_seconds
        player = self._client.get_player(account_id)
        self._check_deadline(deadline)
        wl = self._client.get_wl(account_id)
        self._check_deadline(deadline)
        raw_matches = self._client.get_matches(account_id, limit=self._match_window)
        self._check_deadline(deadline)

        details = []
        for candidate in self._ranked_candidates(raw_matches):
            match_id = candidate["match_id"]
            detail = self._store.get_match(match_id)
            if detail is None:
                self._check_deadline(deadline)
                detail = self._client.get_match(match_id)
                if detail is None:
                    continue
                self._store.put_match(match_id, detail)
            details.append(detail)

        rank_tier = player.get("rank_tier")
        rating_data = calculate_site_rating(details, account_id, rank_tier)
        profile_raw = player.get("profile") or {}
        country = profile_raw.get("loccountrycode")
        if isinstance(country, str):
            country = country.lower()

        wins = int(wl.get("win", 0))
        losses = int(wl.get("lose", 0))
        total = wins + losses
        winrate = round(wins / total * 100, 1) if total > 0 else None

        result = {
            "source": "own-glicko-v1",
            "account_id": account_id,
            "dotabuff_url": f"https://ru.dotabuff.com/players/{account_id}",
            "profile": {
                "nickname": profile_raw.get("personaname"),
                "avatar": profile_raw.get("avatarfull") or None,
                "steam_profile": profile_raw.get("profileurl") or None,
                "country": country,
            },
            "rank": rank_info(rank_tier, player.get("leaderboard_rank")),
            "site_rating": rating_data,
            "matches": {
                "total": total,
                "wins": wins,
                "losses": losses,
                "winrate": winrate,
            },
        }
        self._store.put_profile(account_id, result)
        return result
