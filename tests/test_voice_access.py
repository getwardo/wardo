"""/voice: opening the voice page from Telegram (single-use code, Mini App signature, pass of the page)."""
import hashlib
import hmac
import json
from urllib.parse import urlencode

from assistant.channels.base import APP, LINK, app_button, kb, link_button
from assistant.channels.telegram.format import keyboard
from assistant.features import voice_access as va

BOT = "123456:bot-token"
OWNER = 4242
NOW = 2_000_000_000


def signed(user_id=OWNER, auth_date=NOW, bot=BOT, **extra) -> str:
    """initData as Telegram builds it (core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app)."""
    fields = {"auth_date": str(auth_date), "query_id": "AAH", "user": json.dumps({"id": user_id, "first_name": "K"}),
              **extra}
    check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", bot.encode(), hashlib.sha256).digest()
    return urlencode({**fields, "hash": hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()})


def test_telegram_signature_of_the_owner():
    assert va.check_init_data(signed(), BOT, OWNER, NOW)
    assert va.check_init_data(signed(auth_date=NOW - 3000), BOT, OWNER, NOW)


def test_telegram_signature_refused():
    assert not va.check_init_data(signed(user_id=99), BOT, OWNER, NOW)              # someone else
    assert not va.check_init_data(signed(bot="999:other"), BOT, OWNER, NOW)          # another bot
    assert not va.check_init_data(signed(auth_date=NOW - 4000), BOT, OWNER, NOW)     # too old
    assert not va.check_init_data(signed(auth_date=NOW + 600), BOT, OWNER, NOW)      # from the future
    tampered = signed().replace("first_name", "last_name")
    assert not va.check_init_data(tampered, BOT, OWNER, NOW)
    assert not va.check_init_data(signed().split("&hash=")[0], BOT, OWNER, NOW)      # no hash
    assert not va.check_init_data(signed(), "", OWNER, NOW)                          # no bot token
    assert not va.check_init_data(signed(), BOT, 0, NOW)                             # not paired
    assert not va.check_init_data("x" * 5000, BOT, OWNER, NOW)


def test_code_single_use_and_expiring():
    code = va.new_code(NOW)
    assert va.redeem(code, NOW + 10)
    assert not va.redeem(code, NOW + 11)  # used once
    late = va.new_code(NOW)
    assert not va.redeem(late, NOW + va.CODE_TTL + 1)
    assert not va.redeem("", NOW) and not va.redeem("made-up", NOW)


def test_pass_of_the_page(monkeypatch, cfg):
    monkeypatch.setattr(cfg, "TELEGRAM_BOT_TOKEN", BOT)
    token = va.open_page(code=va.new_code(NOW), now=NOW)
    assert token and va.valid_pass(token, NOW + 60) and not va.valid_pass(token, NOW + va.PASS_TTL + 1)
    assert va.open_page(init_data=signed(), owner_id=OWNER, now=NOW)
    assert va.open_page(init_data=signed(), owner_id=99, now=NOW) is None
    assert va.open_page(now=NOW) is None and not va.valid_pass("", NOW)


def test_stores_stay_small():
    for _ in range(va._MAX + 20):
        va.new_code(NOW)
    assert len(va._codes) <= va._MAX


def test_telegram_buttons_open_pages():
    assert keyboard(kb([app_button("Talk", "https://h/voice")], [link_button("Open", "https://h/voice#c=x")],
                       [("Ok", "ok:1")])) == {"inline_keyboard": [
        [{"text": "Talk", "web_app": {"url": "https://h/voice"}}],
        [{"text": "Open", "url": "https://h/voice#c=x"}],
        [{"text": "Ok", "callback_data": "ok:1"}]]}
    assert APP != LINK and not APP[0].isprintable()


def test_voice_command(monkeypatch, cfg):
    sent = []
    monkeypatch.setattr(va.profile, "_saved_gender", lambda: "male")
    monkeypatch.setattr(va, "notify", lambda m: sent.append(m))
    monkeypatch.setattr(cfg, "VOICE_URL", "")
    va._cmd_voice([])
    assert "not set up" in sent[-1].text and sent[-1].buttons is None
    monkeypatch.setattr(cfg, "VOICE_URL", "https://h:8443/voice")
    monkeypatch.setattr(cfg, "VOICE_TOKEN", "voice-token")
    monkeypatch.setattr(cfg, "VOICE_MODEL", "gemini-4-live")
    monkeypatch.setattr(cfg, "GEMINI_API_KEY", "gk")
    va._cmd_voice([])
    (talk,), (link,), (female, male) = sent[-1].buttons
    assert (female, male) == (("Female voice", "vg:0"), ("✓ Male voice", "vg:1"))
    assert talk[1] == APP + "https://h:8443/voice"
    assert link[1].startswith(LINK + "https://h:8443/voice#c=")
    assert "voice-token" not in str(sent[-1])  # never the permanent token in Telegram
    assert va.redeem(link[1].split("#c=")[1])
