import logging
import os
import re
import threading
import time

import httpx

OPENDOTA_BASE_URL = "https://api.opendota.com/api"
STEAM_ID64_BASE = 76561197960265728
MAX_ACCOUNT_ID = 4294967294
MIN_REQUEST_INTERVAL = 1.05
ERROR_BACKOFFS = (2, 4, 8)
RATE_LIMIT_BACKOFF = 60
MAX_RATE_LIMIT_RETRIES = 3
MAX_ERROR_RETRIES = 3

DOTABUFF_PLAYERS_RE = re.compile(r"/players/(\d+)")
STEAM_ID64_RE = re.compile(r"^7656119\d{10}$")


class InvalidTargetError(Exception):
    """The target cannot be parsed into a Dota 2 account_id."""


class PlayerNotFoundError(Exception):
    """OpenDota has no profile for this account."""


class UpstreamError(Exception):
    """OpenDota is unavailable or returned unexpected data."""


class NotFoundError(Exception):
    """Internal: upstream returned HTTP 404."""


def parse_target(target):
    if not isinstance(target, str):
        raise InvalidTargetError("target должен быть строкой: ссылка Dotabuff, account_id или SteamID64")
    value = target.strip()
    if not value:
        raise InvalidTargetError("Пустой target: укажите ссылку Dotabuff, account_id или SteamID64")

    match = DOTABUFF_PLAYERS_RE.search(value)
    if match:
        account_id = int(match.group(1))
        if 0 < account_id <= MAX_ACCOUNT_ID:
            return account_id
        raise InvalidTargetError("Некорректный account_id в ссылке Dotabuff")

    if STEAM_ID64_RE.match(value):
        account_id = int(value) - STEAM_ID64_BASE
        if 0 < account_id <= MAX_ACCOUNT_ID:
            return account_id
        raise InvalidTargetError("Некорректный SteamID64")

    if value.isdigit():
        account_id = int(value)
        if 0 < account_id <= MAX_ACCOUNT_ID:
            return account_id
        raise InvalidTargetError("Некорректный account_id")

    raise InvalidTargetError(
        "Не удалось разобрать target: нужна ссылка Dotabuff вида "
        "https://www.dotabuff.com/players/<id>, account_id или SteamID64"
    )


class OpenDotaClient:
    def __init__(
        self,
        api_key=None,
        base_url=OPENDOTA_BASE_URL,
        timeout=20.0,
        min_interval=MIN_REQUEST_INTERVAL,
        sleep=time.sleep,
        http_client=None,
        logger=None,
    ):
        if api_key is None:
            api_key = os.environ.get("OPENDOTA_API_KEY") or None
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._min_interval = min_interval
        self._sleep = sleep
        self._http = http_client or httpx.Client(
            timeout=httpx.Timeout(timeout, connect=10.0),
            headers={"Accept": "application/json", "User-Agent": "dota-rating/1.0"},
        )
        self._lock = threading.Lock()
        self._last_request_at = 0.0
        self._logger = logger or logging.getLogger("dotarating.client")

    def _wait_for_turn(self):
        now = time.monotonic()
        wait = self._min_interval - (now - self._last_request_at)
        if wait > 0:
            self._sleep(wait)
        self._last_request_at = time.monotonic()

    def _retry_after(self, response):
        header = response.headers.get("Retry-After")
        if header:
            try:
                value = int(header.strip())
                if value >= 0:
                    return value
            except ValueError:
                pass
        return RATE_LIMIT_BACKOFF

    def _log(self, url, status, started):
        duration = time.monotonic() - started
        self._logger.info("GET %s status=%s duration=%.2fs", url, status, duration)

    def _request_json(self, path, params=None):
        url = self._base_url + path
        query = dict(params or {})
        error_retries = 0
        rate_limit_retries = 0

        with self._lock:
            while True:
                self._wait_for_turn()
                request_params = dict(query)
                if self._api_key:
                    request_params["api_key"] = self._api_key
                started = time.monotonic()
                status = "error"
                try:
                    response = self._http.get(url, params=request_params)
                    status = response.status_code
                except httpx.TimeoutException as exc:
                    self._last_request_at = time.monotonic()
                    self._log(url, status, started)
                    if error_retries >= MAX_ERROR_RETRIES:
                        raise UpstreamError("OpenDota не ответила вовремя") from exc
                    self._sleep(ERROR_BACKOFFS[error_retries])
                    error_retries += 1
                    continue
                except httpx.HTTPError as exc:
                    self._last_request_at = time.monotonic()
                    self._log(url, status, started)
                    if error_retries >= MAX_ERROR_RETRIES:
                        raise UpstreamError("Не удалось соединиться с OpenDota") from exc
                    self._sleep(ERROR_BACKOFFS[error_retries])
                    error_retries += 1
                    continue

                self._last_request_at = time.monotonic()
                self._log(url, status, started)

                if status == 429:
                    if rate_limit_retries >= MAX_RATE_LIMIT_RETRIES:
                        raise UpstreamError("OpenDota ограничила частоту запросов (HTTP 429)")
                    delay = self._retry_after(response)
                    rate_limit_retries += 1
                    self._sleep(delay)
                    continue
                if status >= 500:
                    if error_retries >= MAX_ERROR_RETRIES:
                        raise UpstreamError(f"OpenDota вернула HTTP {status}")
                    self._sleep(ERROR_BACKOFFS[error_retries])
                    error_retries += 1
                    continue
                if status == 404:
                    raise NotFoundError(url)
                if status != 200:
                    raise UpstreamError(f"OpenDota вернула HTTP {status}")
                try:
                    return response.json()
                except ValueError as exc:
                    raise UpstreamError("OpenDota вернула некорректный JSON") from exc

    def get_player(self, account_id):
        try:
            data = self._request_json(f"/players/{int(account_id)}")
        except NotFoundError as exc:
            raise PlayerNotFoundError("Игрок не найден в OpenDota") from exc
        if not isinstance(data, dict):
            raise UpstreamError("OpenDota вернула неожиданный формат профиля")
        profile = data.get("profile")
        if not isinstance(profile, dict) or not profile.get("personaname"):
            raise PlayerNotFoundError("Игрок не найден в OpenDota или профиль скрыт")
        return data

    def get_wl(self, account_id):
        try:
            data = self._request_json(f"/players/{int(account_id)}/wl")
        except NotFoundError as exc:
            raise PlayerNotFoundError("Игрок не найден в OpenDota") from exc
        if not isinstance(data, dict):
            raise UpstreamError("OpenDota вернула неожиданный формат статистики")

        def _count(key):
            value = data.get(key, 0)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                return 0
            return value

        return {"win": _count("win"), "lose": _count("lose")}

    def get_matches(self, account_id, limit=100):
        try:
            data = self._request_json(
                f"/players/{int(account_id)}/matches", params={"limit": int(limit)}
            )
        except NotFoundError as exc:
            raise PlayerNotFoundError("Игрок не найден в OpenDota") from exc
        if not isinstance(data, list):
            raise UpstreamError("OpenDota вернула неожиданный формат списка матчей")
        return [item for item in data if isinstance(item, dict)]

    def get_match(self, match_id):
        try:
            data = self._request_json(f"/matches/{int(match_id)}")
        except NotFoundError:
            return None
        if not isinstance(data, dict):
            raise UpstreamError("OpenDota вернула неожиданный формат матча")
        return data
