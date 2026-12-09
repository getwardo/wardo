"""First start of a new user: setup wizard (.env written, keys checked), Telegram pairing (no chat id to look up),
history loaded on its own (stages, pause, an instance loaded by hand left alone), /connect."""
import os
from pathlib import Path

import pytest

from assistant import db
from assistant.channels import base
from assistant.channels.telegram import owner, router
from assistant.cli import setup
from assistant.connectors import relay
from assistant.connectors.bank import client as bank_client
from assistant.connectors.google import oauth
from assistant.features import agenda, archive, bank_setup, connect, facts, history


# --- setup wizard -------------------------------------------------------------------------------------------------
def test_env_file_keeps_comments_and_uncomments(tmp_path):
    p = tmp_path / ".env"
    p.write_text("# comment\nOWNER_NAME=\n# ASSISTANT_NAME=Wardo\nTZ=UTC\n")
    env = setup.EnvFile(str(p))
    env.set("OWNER_NAME", "Alex")
    env.set("ASSISTANT_NAME", "Jeeves")   # commented default: replaced in place
    env.set("HISTORY_DAYS", "730")        # absent: appended
    assert p.read_text() == "# comment\nOWNER_NAME=Alex\nASSISTANT_NAME=Jeeves\nTZ=UTC\nHISTORY_DAYS=730\n"
    assert setup.EnvFile(str(p)).get("OWNER_NAME") == "Alex" and env.get("MISSING") == ""
    with pytest.raises(ValueError):
        env.set("X", "two\nlines")


def test_wizard_asks_again_until_the_key_is_accepted(monkeypatch, capsys):
    answers = iter(["bad", "good"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))

    def check(v):
        if v != "good":
            raise ValueError("refused: create one on example.com")
        return "accepted"
    assert setup.ask_checked("Key", check) == "good"
    out = capsys.readouterr().out
    assert "✗ refused: create one on example.com" in out and "✓ accepted" in out


def test_wizard_checks_time_zone_and_email():
    assert setup._timezone("Europe/Paris") == "Europe/Paris"
    with pytest.raises(ValueError):
        setup._timezone("Paris")
    with pytest.raises(ValueError):
        setup._email("not an address")


def test_core_section_writes_a_complete_env(tmp_path, monkeypatch):
    p = tmp_path / ".env"
    p.write_text((Path(__file__).resolve().parents[1] / ".env.example").read_text())
    answers = iter(["Alex", "fr", "Europe/Paris", "Lyon", "France", "123:tok", "sk-ant", "7", "alex@gmail.com",
                    "abcd efgh ijkl mnop", "", "n", "n", "n"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    monkeypatch.setattr(setup, "check_telegram", lambda v: "bot @alex_bot")
    monkeypatch.setattr(setup, "check_anthropic", lambda v: "ok")
    monkeypatch.setattr(setup, "check_gmail", lambda u, pw: "ok")
    setup.main("core", str(p))
    env = setup.EnvFile(str(p))
    assert (env.get("OWNER_NAME"), env.get("LANGUAGE"), env.get("TEXT_SEARCH_CONFIG"), env.get("TZ")) == \
        ("Alex", "fr", "french", "Europe/Paris")
    assert env.get("GMAIL_APP_PASSWORD") == "abcdefghijklmnop" and env.get("LLM_DAILY_BUDGET") == "7"
    assert env.get("HISTORY_DAYS") == "730" and env.get("TELEGRAM_CHAT_ID") == ""
    assert len(env.get("TELEGRAM_PAIR_CODE")) >= 12
    assert len(env.get("ASSISTANT_ASK_TOKEN")) == len(env.get("ASSISTANT_VOICE_TOKEN")) == 64
    assert env.get("ASSISTANT_ASK_TOKEN") != env.get("ASSISTANT_VOICE_TOKEN")


def test_google_section_reads_the_downloaded_json(tmp_path, monkeypatch):
    p = tmp_path / ".env"
    p.write_text("GOOGLE_CLIENT_ID=\nGOOGLE_CLIENT_SECRET=\n")
    raw = '{"installed": {"client_id": "1-abc.apps.googleusercontent.com", "client_secret": "GOCSPX-x"}}'
    monkeypatch.setattr("builtins.input", lambda prompt: raw)
    setup.main("google", str(p))
    env = setup.EnvFile(str(p))
    assert (env.get("GOOGLE_CLIENT_ID"), env.get("GOOGLE_CLIENT_SECRET")) == ("1-abc.apps.googleusercontent.com",
                                                                              "GOCSPX-x")


# --- Telegram pairing (database) ------------------------------------------------------------------------------------
@pytest.fixture
def unpaired(fresh, cfg, monkeypatch):
    db.migrate()
    monkeypatch.setattr(cfg, "TELEGRAM_CHAT_ID", 0)
    monkeypatch.setattr(cfg, "TELEGRAM_PAIR_CODE", "")
    owner.reset_cache()
    yield cfg
    owner.reset_cache()


def _start(text: str, chat: int = 7, sender: int = 7, kind: str = "private") -> dict:
    return {"message_id": 1, "text": text, "chat": {"id": chat, "type": kind}, "from": {"id": sender}}


@pytest.mark.db
def test_pairing_with_the_code_only_once(unpaired):
    code = owner.pairing_code()
    assert owner.pairing_code() == code and not owner.paired()
    assert not owner.try_pair(_start("/start wrong"))
    assert not owner.try_pair(_start(f"/start {code}", chat=-100, kind="group"))  # never a group
    assert owner.try_pair(_start(f"/start {code}"))
    assert owner.chat_id() == 7 and owner.paired()
    owner.reset_cache()
    assert owner.chat_id() == 7  # kept in the database
    assert not owner.try_pair(_start(f"/start {code}", chat=8, sender=8))  # nobody else afterwards


@pytest.mark.db
def test_pairing_code_written_by_setup(unpaired, monkeypatch):
    monkeypatch.setattr(unpaired, "TELEGRAM_PAIR_CODE", "fromsetup123")
    assert owner.pairing_code() == "fromsetup123"
    assert owner.try_pair(_start("/start fromsetup123")) and owner.chat_id() == 7


@pytest.mark.db
def test_only_the_paired_chat_is_obeyed(unpaired, monkeypatch):
    sent, seen = [], []
    monkeypatch.setattr(router, "send", lambda text, **k: sent.append(text))
    monkeypatch.setattr(router.client, "api", lambda *a, **k: None)
    monkeypatch.setattr(router.brain, "converse", lambda text, *a, **k: seen.append(text) or [])
    monkeypatch.setattr(router, "deliver", lambda outs, reply_to=None: None)
    router.handle_message(_start("hello"))  # before the pairing: ignored
    assert not sent and not seen
    router.handle_message(_start(f"/start {owner.pairing_code()}"))
    assert "only obey you" in sent[0]
    router.handle_message(_start("hello", chat=8, sender=8))  # a stranger
    router.handle_message(_start("what's up"))
    assert seen == ["what's up"]


def test_a_set_chat_id_wins(cfg):
    assert owner.chat_id() == 42 and owner.paired()  # TELEGRAM_CHAT_ID of the tests: no database read


# --- history of the first start (database) -----------------------------------------------------------------------
class Recorder:
    def __init__(self):
        self.sent: list[base.Message] = []

    def notify(self, m, urgency=base.Urgency.NORMAL):
        self.sent.append(m)
        return 1


@pytest.fixture
def rec(fresh):
    db.migrate()
    r = Recorder()
    base.install(r)
    yield r
    base.install(None)


@pytest.mark.db
def test_history_runs_its_stages(rec, monkeypatch, cfg):
    calls = []
    monkeypatch.setattr(history, "estimate", lambda: {"emails": 1200, "recent": 80, "cost": 2.36, "days": 1})
    monkeypatch.setattr(history.triage, "backfill", lambda days, stop=None: calls.append(("backfill", days)) or 80)
    assert history.stage() == "announce" and cfg.HISTORY_DAYS == 730
    assert history.history_job() is None  # announced, follow-ups sorted, archive requested (done by archive_job)
    assert calls == [("backfill", 60)]
    assert "1200 emails" in rec.sent[0].text and "2.36 $" in rec.sent[0].text and "2 year(s)" in rec.sent[0].text
    assert rec.sent[0].buttons == [[("⏸ Pause", "hp:0")]]
    assert history.stage() == "archive" and not archive.archive_done()
    with db.conn() as c:  # the archive finishes
        db.job_state.put(c, "archive", key="done", value=db.job_state.get(c, "archive", key="since"))
    assert history.history_job() is None and history.stage() == "facts" and not facts.import_done()
    with db.conn() as c:  # the facts pass finishes
        db.job_state.put(c, "facts_import", key="done", value=db.job_state.get(c, "facts_import", key="request"))
    assert history.history_job() == "done"
    assert "history is loaded" in rec.sent[-1].text
    assert history.history_job() is None  # nothing more


@pytest.mark.db
def test_history_pause_and_resume(rec, monkeypatch):
    clicks = []

    class Click:
        def ack(self, text=""):
            clicks.append(text)

        def close(self, status):
            clicks.append(status)
    history._pause_button(Click(), "hp", 0)  # type: ignore[arg-type]
    assert history.is_paused() and history.history_job() is None
    with pytest.raises(history.Paused):
        history.check_paused()
    assert "paused" in history.status_line()
    history._pause_button(Click(), "hr", 0)  # type: ignore[arg-type]
    assert not history.is_paused()
    history.check_paused()


@pytest.mark.db
def test_history_leaves_a_hand_loaded_instance_alone(rec):
    archive.schedule_archive(730)  # `wardo archive` done before this version
    assert history.stage() == "done" and history.history_job() is None and not rec.sent


@pytest.mark.db
def test_history_off(rec, monkeypatch, cfg):
    monkeypatch.setattr(cfg, "HISTORY_DAYS", 0)
    assert history.stage() == "done" and "off" in history.status_line()


@pytest.mark.db
def test_history_waits_for_the_pairing(rec, monkeypatch):
    monkeypatch.setattr(history, "estimate", lambda: {"emails": 1, "recent": 1, "cost": 0.01, "days": 1})

    def not_paired(m, urgency=None):
        raise RuntimeError("Telegram: no owner yet")
    monkeypatch.setattr(rec, "notify", not_paired)
    with pytest.raises(RuntimeError):
        history.history_job()
    assert history.stage() == "announce"  # nothing started: retried later


# --- /connect ---------------------------------------------------------------------------------------------------------
@pytest.mark.db
def test_connect_shows_the_next_step(rec, cfg, monkeypatch):
    msg = connect.overview()
    assert "me@example.com" in msg.text and "I guide you" in msg.text and "./wardo setup voice" in msg.text
    assert msg.buttons is not None and ("📅 Set up Google", "cn:1") in msg.buttons[0]
    monkeypatch.setattr(cfg, "GOOGLE_CLIENT_ID", "x.apps.googleusercontent.com")
    monkeypatch.setattr(cfg, "GOOGLE_CLIENT_SECRET", "s")
    monkeypatch.setattr(cfg, "OPENAI_API_KEY", "sk")
    msg = connect.overview()
    assert msg.buttons is not None and ("📅 Connect Google", "cn:1") in msg.buttons[0] and "✅ Voice messages" in msg.text


# --- return relay, Google client sent on Telegram (step 2) ---------------------------------------------------------

WEB = b'{"web": {"client_id": "1-a.apps.googleusercontent.com", "client_secret": "GOCSPX-s", ' \
      b'"redirect_uris": ["https://getwardo.com/oauth/google"]}}'
DESKTOP = b'{"installed": {"client_id": "1-a.apps.googleusercontent.com", "client_secret": "GOCSPX-s"}}'


def test_relay_addresses(cfg, monkeypatch):
    assert relay.address("google") == "https://getwardo.com/oauth/google"
    assert relay.handles("https://getwardo.com/oauth/bank") and not relay.handles("http://127.0.0.1:8765/")
    assert bank_client.redirect() == "https://getwardo.com/oauth/bank"  # no address of your own needed
    monkeypatch.setattr(cfg, "BANK_REDIRECT", "https://vps.ts.net:8443/bank/callback")
    assert bank_client.redirect() == "https://vps.ts.net:8443/bank/callback"
    monkeypatch.setattr(cfg, "OAUTH_RELAY", "")
    assert relay.address("google") == "" and not relay.handles("https://getwardo.com/oauth/bank")


def test_relay_wait_hands_the_return_once(monkeypatch):
    answers = iter([None, None, "code=abc&state=S1"])
    monkeypatch.setattr(relay, "fetch", lambda state: next(answers))
    got: list[str] = []
    relay.wait("S1", "https://getwardo.com/oauth/google", lambda s: not got, got.append, every=0).join(2)
    assert got == ["https://getwardo.com/oauth/google?code=abc&state=S1"]


def test_relay_wait_stops_when_no_longer_pending(monkeypatch):
    monkeypatch.setattr(relay, "fetch", lambda state: "code=abc&state=S1")
    got: list[str] = []
    relay.wait("S1", "https://x/oauth/google", lambda s: False, got.append, every=0).join(2)  # pasted meanwhile
    assert not got


def test_relay_wait_survives_a_relay_outage(monkeypatch):
    calls = []

    def fetch(state):
        calls.append(state)
        if len(calls) < 3:
            raise relay.httpx.ConnectError("down")
        return "code=x&state=S"
    monkeypatch.setattr(relay, "fetch", fetch)
    got: list[str] = []
    relay.wait("S", "https://x/oauth/bank", lambda s: not got, got.append, every=0).join(2)
    assert got == ["https://x/oauth/bank?code=x&state=S"]


def test_google_client_file(cfg, tmp_path, monkeypatch):
    monkeypatch.setattr(cfg, "GOOGLE_CLIENT_FILE", str(tmp_path / "client.json"))
    assert oauth.read_client_file(WEB).redirect == "https://getwardo.com/oauth/google"
    assert oauth.read_client_file(DESKTOP).redirect == oauth.REDIRECT
    with pytest.raises(ValueError, match="redirect URI"):
        oauth.read_client_file(WEB.replace(b"https://getwardo.com/oauth/google", b"https://other"))
    with pytest.raises(ValueError, match="not the JSON file"):
        oauth.read_client_file(b'{"type": "service_account"}')
    assert oauth.client() is None and not oauth.configured()
    oauth.save_client(oauth.read_client_file(WEB))
    assert oct(os.stat(cfg.GOOGLE_CLIENT_FILE).st_mode & 0o777) == "0o600"
    assert oauth.client() == oauth.Client("1-a.apps.googleusercontent.com", "GOCSPX-s",
                                          "https://getwardo.com/oauth/google")
    assert oauth.via_relay()
    monkeypatch.setattr(cfg, "GOOGLE_CLIENT_ID", "env.apps.googleusercontent.com")  # .env wins
    monkeypatch.setattr(cfg, "GOOGLE_CLIENT_SECRET", "e")
    assert oauth.client() == oauth.Client("env.apps.googleusercontent.com", "e", oauth.REDIRECT)
    assert not oauth.via_relay()


def test_google_return_addresses_are_intercepted(cfg):
    assert oauth.looks_like_redirect("https://getwardo.com/oauth/google?code=a&state=b")
    assert oauth.looks_like_redirect("http://127.0.0.1:8765/?code=a&state=b")
    assert not oauth.mentions_redirect("my calendar on google")


@pytest.mark.db
def test_google_client_sent_on_telegram(rec, cfg, tmp_path, monkeypatch):
    monkeypatch.setattr(cfg, "GOOGLE_CLIENT_FILE", str(tmp_path / "client.json"))
    waits = []
    monkeypatch.setattr(agenda.relay, "wait", lambda *a, **k: waits.append(a[:2]))
    monkeypatch.setattr(agenda.relay, "reachable", lambda: False)
    agenda.start_google()
    assert "Desktop app" in rec.sent[-1].text  # relay down: the client of the paste flow
    monkeypatch.setattr(agenda.relay, "reachable", lambda: True)
    assert not agenda.receive_client_file(b"hello")  # not a client: someone else's file
    agenda.start_google()
    assert "console.cloud.google.com/projectcreate" in rec.sent[-1].text
    assert "https://getwardo.com/oauth/google" in rec.sent[-1].text  # redirect URI to add, given
    assert agenda.receive_client_file(WEB)
    assert "client saved" in rec.sent[-2].text and "accounts.google.com" in rec.sent[-1].text
    assert "redirect_uri=https%3A%2F%2Fgetwardo.com%2Foauth%2Fgoogle" in rec.sent[-1].text
    assert waits == [(oauth.pending_state(), "https://getwardo.com/oauth/google")]  # the relay is watched


@pytest.mark.db
def test_a_file_received_on_telegram_is_removed_once_read(unpaired, monkeypatch, cfg):
    sent, api = [], []
    monkeypatch.setattr(unpaired, "TELEGRAM_CHAT_ID", 7)
    monkeypatch.setattr(router, "send", lambda text, **k: sent.append(text))
    monkeypatch.setattr(router.client, "download", lambda fid: (b'{"client_id": 1, "client_secret": 2}', "f.json"))
    monkeypatch.setattr(router.client, "api", lambda method, **k: api.append(method))
    got = []
    monkeypatch.setattr(router.commands, "DOCUMENTS", (lambda raw, name: got.append(name) or True,))
    router.handle_message({**_start("x"), "text": None, "document": {"file_id": "F", "file_name": "client.json"}})
    assert got == ["client.json"] and api == ["deleteMessage"]
    monkeypatch.setattr(router.commands, "DOCUMENTS", (lambda raw, name: False,))
    router.handle_message({**_start("x"), "text": None, "document": {"file_id": "F", "file_name": "notes.txt"}})
    assert "don't know what to do" in sent[-1]


# --- bank set up from Telegram (step 3) -----------------------------------------------------------------------------


class FakeClick:
    def __init__(self):
        self.acks: list[str] = []
        self.closed: list[str] = []

    def ack(self, text=""):
        self.acks.append(text)

    def close(self, status):
        self.closed.append(status)


@pytest.fixture
def no_bank(rec, cfg, tmp_path, monkeypatch):
    for key in ("ENABLEBANKING_APP_ID", "BANK_ASPSP", "BANK_COUNTRY", "BANK_REDIRECT"):
        monkeypatch.setattr(cfg, key, "")
    monkeypatch.setattr(cfg, "ENABLEBANKING_KEY_FILE", str(tmp_path / "eb.pem"))
    return cfg


@pytest.mark.db
def test_bank_set_up_from_telegram(no_bank, monkeypatch):
    msg = connect.overview()
    assert ("💳 Set up my bank", "cn:3") in msg.buttons[0]
    bank_setup.start()
    steps, cert = _sent()[-2:]
    assert "https://getwardo.com/oauth/bank" in steps.text and "enablebanking.com" in steps.text
    assert cert.attachment[0] == "wardo-certificate.pem" and b"BEGIN CERTIFICATE" in cert.attachment[1]
    assert oct(os.stat(no_bank.ENABLEBANKING_KEY_FILE).st_mode & 0o777) == "0o600"
    app = "1a2b3c4d-5e6f-4a1b-8c9d-0e1f2a3b4c5d"
    # wrong id: refused, nothing kept
    monkeypatch.setattr(bank_setup.bank, "application", lambda: (_ for _ in ()).throw(RuntimeError("401")))
    intercept = next(i for i in bank_setup.INTERCEPTS if i.matches(f"here: {app}"))
    intercept.run(f"here: {app}")
    assert "does not recognize" in _last().text and not bank_setup.bank.configured()
    # right id: kept, then the country
    monkeypatch.setattr(bank_setup.bank, "application", lambda: {"name": "Wardo", "active": False})
    intercept.run(app)
    assert bank_setup.bank.app_id() == app and bank_setup.bank.configured() and not bank_setup.bank.ready()
    assert "Link accounts" in _sent()[-2].text and _last().buttons[0][0] == ("🇫🇷 FR", "bc:0")
    assert not any(i.matches(app) for i in bank_setup.INTERCEPTS)  # no longer waiting for an id
    click = FakeClick()
    bank_setup._country_button(click, "bc", 0)
    assert bank_setup.bank.country() == "FR" and "bank's name" in _last().text
    # bank name: searched in the list, accents and case ignored, buttons
    monkeypatch.setattr(bank_setup.bank, "banks", lambda c: ["BNP Paribas", "Crédit Agricole", "Revolut", "Hello bank!"])
    name = next(i for i in bank_setup.INTERCEPTS if i.matches("credit agricole"))
    assert not any(i.matches("what is my balance?") for i in bank_setup.INTERCEPTS)  # a question goes to the brain
    name.run("nope bank")
    assert "No bank named" in _last().text
    name.run("credit agricole")
    assert _last().buttons == [[("Crédit Agricole", "bb:0")]]
    connects = []
    monkeypatch.setattr(bank_setup.banking, "start_connect", lambda: connects.append(1))
    bank_setup._bank_button(FakeClick(), "bb", 0)
    assert bank_setup.bank.aspsp() == "Crédit Agricole" and bank_setup.bank.ready() and connects == [1]
    assert not any(i.matches("revolut") for i in bank_setup.INTERCEPTS)  # setup over: texts go to the brain again


@pytest.mark.db
def test_bank_env_values_win(no_bank, monkeypatch):
    with db.conn() as c:
        db.app_settings.put(c, "bank_aspsp", "Revolut")
    assert bank_setup.bank.aspsp() == "Revolut"
    monkeypatch.setattr(no_bank, "BANK_ASPSP", "ING")
    assert bank_setup.bank.aspsp() == "ING"


def _sent():
    return base._notifier.sent  # type: ignore[union-attr]


def _last():
    return _sent()[-1]
