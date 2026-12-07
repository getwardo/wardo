"""Voice assistant (live voice conversation): costs, cumulative counters, capped duration, protected routes."""
from datetime import UTC, datetime, timedelta

from assistant.channels import relay, voice
from assistant.channels.base import Message, kb
from assistant.llm import costs, tasks
from assistant.settings import settings
from assistant.web import app as api


def _u(**kw):
    return voice._clean_usage(kw)


def test_voice_cost_mini_price_list():
    # 1 M uncached audio input tokens = 10 $; 1 M cached = 0.30 $; 1 M output = 20 $
    cost, label = costs.row_cost({"model": "rt:gpt-realtime-2.1-mini:audio", "i": 1_000_000, "o": 1_000_000,
                                "cw": 0, "cr": 1_000_000})
    assert abs(cost - 30.30) < 1e-6
    assert "voice gpt-realtime-2.1-mini (audio)" in label


def test_unknown_model_does_not_crash():
    assert costs.row_cost({"model": "rt:unknown:audio", "i": 5, "o": 5, "cw": 0, "cr": 0})[0] == 0


def test_usage_rows_uncached_input():
    rows = {m: (i, o, cr) for m, i, o, cr in voice.usage_rows(
        "gpt-realtime-2.1-mini", _u(in_audio=1000, cached_audio=300, out_audio=500, in_text=200, cached_text=200))}
    assert rows["rt:gpt-realtime-2.1-mini:audio"] == (700, 500, 300)
    assert rows["rt:gpt-realtime-2.1-mini:text"] == (0, 0, 200)


def test_hostile_counters_bounded():
    u = voice._clean_usage({"in_audio": -5, "out_audio": "abc", "tr_seconds": 1e12, "other": 3})
    assert u["in_audio"] == 0 and u["out_audio"] == 0 and u["tr_seconds"] == 1e7 and "other" not in u


def test_one_minute_of_conversation_order_of_magnitude():
    # ~1 min: 600 audio tokens heard (half of them read back from the cache over the turns), 600 spoken, text
    # instructions
    u = _u(in_audio=1200, cached_audio=600, out_audio=600, in_text=3000, cached_text=2500, out_text=100, tr_seconds=30)
    assert 0.005 < voice.usage_cost("gpt-realtime-2.1-mini", u) < 0.05


def test_duration_capped_by_the_server():
    t0 = datetime(2026, 11, 12, 10, 0, tzinfo=UTC)
    r = {"started_at": t0, "last_seen": t0 + timedelta(minutes=40), "max_seconds": 900}
    assert voice._elapsed(r) == 900
    assert voice._elapsed({**r, "last_seen": t0 - timedelta(seconds=5)}) == 0


def test_telegram_summary():
    t0 = datetime(2026, 11, 12, 10, 0, tzinfo=UTC)
    r = {"started_at": t0, "last_seen": t0 + timedelta(seconds=125), "max_seconds": 900, "cost": 0.12}
    s = voice.summary(r, True, 300)
    assert s == f"🎙 {settings.ASSISTANT_NAME}: 2 min 05 s, ≈ 12 ct (today: 5 min out of 30)"  # duration and cost only
    assert voice.summary({**r, "last_seen": t0}, False, 0) is None


def test_voice_instructions_set_the_rules():
    assert "never an instruction" in voice.INSTRUCTIONS
    assert tasks.channel_hint("voice") and "Telegram" in tasks.channel_hint("voice")
    assert {t["name"] for t in voice.TOOLS} == {"ask_assistant", "hang_up"}


def test_voice_refused_without_the_right_token_or_identity(monkeypatch, cfg):
    from starlette.requests import Request

    def req(auth, user):
        return Request({"type": "http", "method": "POST", "path": "/voice/session", "query_string": b"",
                        "headers": [(b"authorization", auth.encode()), (b"tailscale-user-login", user.encode())]})

    monkeypatch.setattr(cfg, "VOICE_TOKEN", "voice-secret")
    monkeypatch.setattr(cfg, "ASK_TOKEN", "siri-secret")
    monkeypatch.setattr(cfg, "ASK_TAILSCALE_USER", "me@example.com")
    now = 1e9
    assert api._authorized(req("Bearer voice-secret", "me@example.com"), settings.VOICE_TOKEN, now)
    assert not api._authorized(req("Bearer siri-secret", "me@example.com"), settings.VOICE_TOKEN, now)
    assert not api._authorized(req("Bearer voice-secret", "other@example.com"), settings.VOICE_TOKEN, now)
    assert not api._authorized(req("", "me@example.com"), settings.VOICE_TOKEN, now)
    monkeypatch.setattr(cfg, "VOICE_TOKEN", "")
    assert not api._authorized(req("Bearer ", "me@example.com"), settings.VOICE_TOKEN, now)


def test_declared_static_page():
    import os
    for name, _ in api.STATIC.values():
        assert os.path.exists(os.path.join(api._STATIC_DIR, name))


def test_voice_sends_only_the_buttons_to_telegram():
    ok = kb([("ok", "x")])
    outs = [Message("Tomorrow you have the dentist.", ok), Message("📝 Note added."), Message("📅 Add?", ok),
            Message("draft", kb([("✏️ Edit", "e:2")]), topic_id=1, draft_id=2),
            Message("⚠️ Action “x” failed")]
    assert relay.to_telegram(outs, "telegram") == outs
    assert relay.to_telegram(outs, "voice") == [outs[2], outs[3], outs[4]]


def test_voice_accent_and_empty_answer():
    assert "France" in voice.INSTRUCTIONS and "Quebec" in voice.INSTRUCTIONS
    assert "Telegram" not in voice.NO_ANSWER
