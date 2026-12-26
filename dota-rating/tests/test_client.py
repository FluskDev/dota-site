import logging

import httpx
import pytest

from dotarating.client import (
    InvalidTargetError,
    OpenDotaClient,
    PlayerNotFoundError,
    UpstreamError,
    parse_target,
)


class ListHandler:
    def __init__(self, handler):
        self.handler = handler
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        return self.handler(request, len(self.requests))


def make_client(handler, api_key=None, min_interval=0.0, sleeps=None):
    sleeps = sleeps if sleeps is not None else []
    transport = httpx.MockTransport(ListHandler(handler))
    http_client = httpx.Client(transport=transport)
    logger = logging.getLogger("test.dotarating")
    logger.handlers = []
    logger.setLevel(logging.INFO)
    logger.propagate = False

    class Collect(logging.Handler):
        def __init__(self):
            super().__init__()
            self.messages = []

        def emit(self, record):
            self.messages.append(self.format(record))

    collector = Collect()
    logger.addHandler(collector)
    client = OpenDotaClient(
        api_key=api_key,
        min_interval=min_interval,
        sleep=sleeps.append,
        http_client=http_client,
        logger=logger,
    )
    return client, sleeps, collector


@pytest.mark.parametrize(
    "target, expected",
    [
        ("https://www.dotabuff.com/players/1061867570", 1061867570),
        ("https://ru.dotabuff.com/players/1061867570?tab=matches", 1061867570),
        ("dotabuff.com/players/1061867570/", 1061867570),
        ("76561199022133298", 1061867570),
        ("1061867570", 1061867570),
        ("  1061867570  ", 1061867570),
    ],
)
def test_parse_target_valid(target, expected):
    assert parse_target(target) == expected


@pytest.mark.parametrize(
    "target",
    [
        "",
        "   ",
        None,
        42,
        "abc",
        "https://www.dotabuff.com/players/",
        "https://www.dotabuff.com/players/abc",
        "https://www.dotabuff.com/players/0",
        "0",
        "-5",
        "4294967295",
        "99999999999999999",
    ],
)
def test_parse_target_invalid(target):
    with pytest.raises(InvalidTargetError):
        parse_target(target)


def test_api_key_sent_but_not_logged():
    def handler(request, attempt):
        return httpx.Response(200, json={"profile": {"personaname": "Flusk"}})

    client, _, collector = make_client(handler, api_key="secret-key")
    client.get_player(1)
    joined = "\n".join(collector.messages)
    assert "secret-key" not in joined
    assert "api_key" not in joined
    assert "GET https://api.opendota.com/api/players/1 status=200" in joined


def test_api_key_is_query_param():
    seen = {}

    def handler(request, attempt):
        seen["params"] = dict(request.url.params)
        return httpx.Response(200, json={"profile": {"personaname": "Flusk"}})

    client, _, _ = make_client(handler, api_key="secret-key")
    client.get_player(1)
    assert seen["params"]["api_key"] == "secret-key"


def test_429_retries_with_retry_after():
    def handler(request, attempt):
        if attempt == 1:
            return httpx.Response(429, headers={"Retry-After": "3"})
        return httpx.Response(200, json={"win": 10, "lose": 5})

    client, sleeps, _ = make_client(handler)
    assert client.get_wl(1) == {"win": 10, "lose": 5}
    assert sleeps == [3]


def test_429_without_header_sleeps_60():
    def handler(request, attempt):
        if attempt == 1:
            return httpx.Response(429)
        return httpx.Response(200, json={"win": 1, "lose": 1})

    client, sleeps, _ = make_client(handler)
    client.get_wl(1)
    assert sleeps == [60]


def test_429_exhausted_raises_upstream_error():
    def handler(request, attempt):
        return httpx.Response(429, headers={"Retry-After": "1"})

    client, sleeps, _ = make_client(handler)
    with pytest.raises(UpstreamError):
        client.get_wl(1)
    assert sleeps == [1, 1, 1]


def test_5xx_retries_with_backoffs():
    def handler(request, attempt):
        if attempt <= 3:
            return httpx.Response(503)
        return httpx.Response(200, json={"win": 1, "lose": 2})

    client, sleeps, _ = make_client(handler)
    assert client.get_wl(1) == {"win": 1, "lose": 2}
    assert sleeps == [2, 4, 8]


def test_5xx_exhausted_raises_upstream_error():
    def handler(request, attempt):
        return httpx.Response(500)

    client, sleeps, _ = make_client(handler)
    with pytest.raises(UpstreamError):
        client.get_wl(1)
    assert sleeps == [2, 4, 8]


def test_timeout_retries_then_raises():
    def handler(request, attempt):
        raise httpx.ReadTimeout("slow", request=request)

    client, sleeps, _ = make_client(handler)
    with pytest.raises(UpstreamError):
        client.get_wl(1)
    assert sleeps == [2, 4, 8]


def test_query_params_are_forwarded_without_key():
    def handler(request, attempt):
        assert request.url.params["limit"] == "100"
        assert "api_key" not in request.url.params
        return httpx.Response(200, json=[{"match_id": 1}, "bad"])

    client, _, _ = make_client(handler)
    assert client.get_matches(1, limit=100) == [{"match_id": 1}]


def test_unknown_player_raises_not_found():
    def handler(request, attempt):
        return httpx.Response(200, json={"profile": {"account_id": 1, "personaname": None}})

    client, _, _ = make_client(handler)
    with pytest.raises(PlayerNotFoundError):
        client.get_player(1)


def test_player_http_404_raises_not_found():
    def handler(request, attempt):
        return httpx.Response(404)

    client, _, _ = make_client(handler)
    with pytest.raises(PlayerNotFoundError):
        client.get_player(1)


def test_match_404_returns_none():
    def handler(request, attempt):
        return httpx.Response(404)

    client, _, _ = make_client(handler)
    assert client.get_match(123) is None


def test_invalid_json_raises_upstream_error():
    def handler(request, attempt):
        return httpx.Response(200, content=b"not json")

    client, _, _ = make_client(handler)
    with pytest.raises(UpstreamError):
        client.get_wl(1)
