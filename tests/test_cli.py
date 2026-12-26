import builtins
import threading

import pytest
from werkzeug.serving import make_server

import cli
import backend.db as db
from backend.app import create_app
from tests.fakes import AutoPasteSteamClient

STEAM_ID = "76561198012345678"
PROFILE_LINK = f"https://steamcommunity.com/profiles/{STEAM_ID}"


@pytest.fixture
def live_server(db_path):
    steam = AutoPasteSteamClient(db_path)
    steam.add_profile(
        STEAM_ID,
        nickname="Miracle-",
        avatar_url="https://avatars.example/miracle_full.jpg",
        rank_tier=53,
    )
    app = create_app(db_path=db_path, steam_client=steam)
    server = make_server("127.0.0.1", 0, app)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", steam
    finally:
        server.shutdown()
        thread.join(timeout=5)


def feed_inputs(monkeypatch, answers):
    answers = iter(answers)
    prompts = []

    def fake_input(prompt=""):
        prompts.append(prompt)
        return next(answers)

    monkeypatch.setattr(builtins, "input", fake_input)
    return prompts


def test_cli_full_flow(live_server, monkeypatch, capsys):
    base_url, _ = live_server
    monkeypatch.setenv("DOTA_API_URL", base_url)
    prompts = feed_inputs(monkeypatch, [PROFILE_LINK, "1"])

    exit_code = cli.main()

    out = capsys.readouterr().out
    assert exit_code == 0
    assert any("Steam profile link" in p for p in prompts)
    assert "DOTA2-" in out
    assert "Profile verified." in out
    assert "Miracle-" in out
    assert "Dota rank:   Legend 3" in out
    assert "https://avatars.example/miracle_full.jpg" not in out


def test_cli_shows_uncalibrated_when_rank_missing(live_server, monkeypatch, capsys):
    base_url, steam = live_server
    steam.ranks[STEAM_ID] = (None, None)
    monkeypatch.setenv("DOTA_API_URL", base_url)
    feed_inputs(monkeypatch, [PROFILE_LINK, "1"])

    exit_code = cli.main()

    out = capsys.readouterr().out
    assert exit_code == 0
    assert "Dota rank:   Не откалиброван" in out


def test_cli_cancel(live_server, monkeypatch, capsys):
    base_url, _ = live_server
    monkeypatch.setenv("DOTA_API_URL", base_url)
    feed_inputs(monkeypatch, [PROFILE_LINK, "0"])

    exit_code = cli.main()

    assert exit_code == 0
    assert "Cancelled." in capsys.readouterr().out


def test_cli_invalid_link(live_server, monkeypatch, capsys):
    base_url, _ = live_server
    monkeypatch.setenv("DOTA_API_URL", base_url)
    feed_inputs(monkeypatch, ["https://example.com/nope"])

    exit_code = cli.main()

    assert exit_code == 1
    assert "Error:" in capsys.readouterr().out


def test_cli_server_unreachable(monkeypatch, capsys):
    monkeypatch.setenv("DOTA_API_URL", "http://127.0.0.1:1")
    feed_inputs(monkeypatch, [PROFILE_LINK])

    exit_code = cli.main()

    out = capsys.readouterr().out
    assert exit_code == 1
    assert "Cannot reach backend" in out


def test_cli_retries_when_code_not_saved(live_server, monkeypatch, capsys):
    base_url, steam = live_server
    monkeypatch.setenv("DOTA_API_URL", base_url)
    steam.auto_paste = False
    feed_inputs(monkeypatch, [PROFILE_LINK, "1", "1"])

    original_fetch = steam.fetch_profile
    calls = {"n": 0}

    def fetch_with_late_paste(steam_id):
        calls["n"] += 1
        if calls["n"] == 2:
            with db.session(steam.db_path) as conn:
                pending = conn.execute(
                    "SELECT code FROM steam_verifications WHERE status = 'pending'"
                ).fetchone()
            steam.set_summary(steam_id, f"my code {pending['code']}")
        return original_fetch(steam_id)

    steam.fetch_profile = fetch_with_late_paste

    exit_code = cli.main()

    out = capsys.readouterr().out
    assert exit_code == 0
    assert "Verification failed" in out
    assert "Profile verified." in out
