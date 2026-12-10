"""Telegram routing (channels/telegram/router.py): registries of the commands and buttons declared by the features
(features/commands.py). Checking the sender and intercepting the redirect addresses (never sent to the model) come
before any routing."""
import re
from pathlib import Path

import pytest

from assistant.channels import base
from assistant.channels.base import Button, Command, Intercept
from assistant.channels.telegram import router
from assistant.features import commands

# Button prefixes and commands of the core (an extension adds nothing here: its commands have their own tests).
PREFIXES = {"d", "cz", "ay", "an", "e", "x", "s", "c", "i", "gy", "gn", "dy", "dn", "by", "bn", "ly", "ln", "lr",
            "lk", "rs", "rk", "rx", "vg", "fm", "fo", "fv", "fu", "fy", "fn", "ta", "td", "hp", "hr", "cn", "bc", "bb"}
COMMANDS = {"/start", "/help", "/followups", "/tasks", "/review", "/memory", "/google", "/bank", "/location",
            "/reminders", "/agenda", "/cost", "/budget", "/history", "/connect", "/voice", "/name"}
FRENCH = {"/aide", "/suivis", "/taches", "/bilan", "/memoire", "/banque", "/lieu", "/rappels", "/cout",  # in French
          "/historique", "/connecter", "/voix", "/nom"}
ME = 42  # TELEGRAM_CHAT_ID of the tests (conftest)


def test_all_buttons_and_commands_are_routed():
    assert set(router.BUTTONS) == PREFIXES
    assert set(router.COMMANDS) == COMMANDS | FRENCH


def test_each_button_made_by_the_code_is_routed():
    """Data "xx:{...}" written in the code (keyboards): each one has its handler."""
    src = Path(router.__file__).resolve().parents[2]
    made = set()
    for p in src.rglob("*.py"):
        made |= set(re.findall(r'"([a-z]{1,2}):\{', p.read_text()))
    made -= {"h", "rt"}  # not buttons: bank transaction identifier, voice model
    assert made <= set(router.BUTTONS), made - set(router.BUTTONS)


def test_one_prefix_one_command_one_handler():
    prefixes = [p for b in commands.BUTTONS for p in b.prefixes]
    names = [n for c in commands.COMMANDS for n in c.names]
    assert len(prefixes) == len(set(prefixes)) and len(names) == len(set(names))


def test_the_help_lists_each_command(cfg, monkeypatch):
    for name in COMMANDS - {"/start", "/help"}:
        assert name in router.help_text(), name
    monkeypatch.setattr(cfg, "LANGUAGE", "fr")  # an instance in French shows the French names
    for name in FRENCH - {"/aide"}:
        assert name in router.help_text(), name


def test_interceptions(cfg, monkeypatch):
    bank_return, google = commands.INTERCEPTS[:2]
    assert google.matches("http://127.0.0.1:8765/?code=a") and google.matches("https://getwardo.com/oauth/google?code=a")
    assert not google.matches("https://getwardo.com/oauth/bank?code=a")
    assert bank_return.matches("https://vps.ts.net:8443/bank/callback?code=a") and not bank_return.matches("/bank")
    monkeypatch.setattr(cfg, "BANK_REDIRECT", "https://vps.ts.net:8443/my/return")  # path registered at the bank
    assert bank_return.matches("https://vps.ts.net:8443/my/return?code=a&state=b")


# --- simulated routing ----------------------------------------------------------------------------------------
class Recorder:
    def __init__(self):
        self.sent = []

    def notify(self, m, urgency=base.Urgency.NORMAL):
        self.sent.append(m)
        return 1


@pytest.fixture
def tg(monkeypatch):
    """Simulated Telegram: answers to clicks, closed buttons, sent messages; no call to the brain."""
    out = {"answers": [], "closed": [], "sent": []}
    monkeypatch.setattr(router.client, "answer", lambda cid, text="": out["answers"].append(text))
    monkeypatch.setattr(router.client, "close_buttons", lambda mid, status, orig: out["closed"].append(status))
    monkeypatch.setattr(router.client, "api", lambda *a, **k: None)
    monkeypatch.setattr(router, "send", lambda text, **k: out["sent"].append(text))
    monkeypatch.setattr(router, "deliver", lambda outs, reply_to=None: out["sent"].extend(m.text for m in outs))
    rec = Recorder()
    monkeypatch.setattr(base, "_notifier", rec)
    out["notified"] = rec.sent
    monkeypatch.setattr(router.brain, "converse", lambda text, reply, **k: out.setdefault("brain", []).append(text)
                        or [base.Message("answer")])
    router._clicked.clear()
    yield out
    router._clicked.clear()


def msg(text, chat=ME, sender=ME, **extra):
    return {"message_id": 5, "chat": {"id": chat}, "from": {"id": sender}, "text": text, **extra}


def cb(data, sender=ME, mid=9):
    return {"id": "cb1", "from": {"id": sender}, "data": data, "message": {"message_id": mid, "text": "t"}}


def test_only_the_user_is_obeyed(tg, monkeypatch):
    called = []
    monkeypatch.setitem(router.COMMANDS, "/suivis", Command(("/suivis",), lambda args: called.append(args)))
    monkeypatch.setitem(router.BUTTONS, "s", Button(("s",), lambda click, a, n: called.append(n)))
    router.handle_message(msg("/suivis", chat=7))
    router.handle_message(msg("/suivis", sender=7))
    router.handle_message(msg("hello", chat=7))
    router.handle_message(msg("/bank/callback?code=x&state=y", sender=7))
    router.handle_callback(cb("s:3", sender=7))
    assert called == [] and "brain" not in tg and tg["answers"] == [] and tg["sent"] == []
    router.handle_message(msg("/suivis@mybot open"))
    router.handle_callback(cb("s:3"))
    assert called == [["open"], 3]


def test_redirect_addresses_never_sent_to_the_model(tg, monkeypatch):
    seen = []
    monkeypatch.setattr(commands, "INTERCEPTS", tuple(Intercept(i.marker, lambda text, n=n: seen.append(n))
                                                       for n, i in enumerate(commands.INTERCEPTS)))
    router.handle_message(msg("https://vps.ts.net:8443/bank/callback?code=abc&state=s"))
    router.handle_message(msg("here: http://127.0.0.1:8765/?code=4/0Ab&state=z&scope=x"))
    assert seen == [0, 1] and "brain" not in tg
    router.handle_message(msg("what do I have tomorrow?"))
    assert tg["brain"] == ["what do I have tomorrow?"]


def test_real_interceptions_without_the_model(tg, monkeypatch):
    monkeypatch.setattr(router.brain, "converse", lambda *a, **k: pytest.fail("never to the model"))
    from assistant.connectors.google import oauth
    from assistant.features import banking
    monkeypatch.setattr(banking.bank, "looks_like_redirect", lambda text: False)
    monkeypatch.setattr(oauth, "looks_like_redirect", lambda text: False)
    router.handle_message(msg("/bank/callback?code"))  # unknown command: ignored
    router.handle_message(msg("my bank: https://x/bank/callback?code"))
    router.handle_message(msg("http://127.0.0.1:8765/?state"))
    assert [m.text for m in tg["notified"]] == ["Incomplete address: copy it in full."] * 2


def test_commands(tg, monkeypatch):
    router.handle_message(msg("/aide"))
    assert tg["sent"] == [router.help_text()]
    router.handle_message(msg("/unknown"))
    router.handle_message(msg(""))
    assert tg["sent"] == [router.help_text()] and "brain" not in tg


def test_budget_refuses_an_invalid_amount(tg, monkeypatch):
    import contextlib

    from assistant.features import usage
    monkeypatch.setattr(usage.db, "conn", lambda: contextlib.nullcontext(None))
    router.handle_message(msg("/budget 500"))
    assert [m.text for m in tg["notified"]] == ["Give an amount in dollars between 0 and 200, e.g. /budget 10"]


def test_double_click(tg, monkeypatch):
    runs = []
    monkeypatch.setitem(router.BUTTONS, "s", Button(("s",), lambda click, a, n: runs.append((a, n))))
    monkeypatch.setitem(router.BUTTONS, "e", Button(("e",), lambda click, a, n: runs.append((a, n)), repeatable=True))
    router.handle_callback(cb("s:3"))
    router.handle_callback(cb("s:3"))
    router.handle_callback(cb("s:3", mid=10))  # other message: other click
    router.handle_callback(cb("e:4"))
    router.handle_callback(cb("e:4"))
    assert runs == [("s", 3), ("s", 3), ("e", 4), ("e", 4)] and tg["answers"] == ["Already done"]


def test_unknown_button_and_error(tg, monkeypatch):
    router.handle_callback(cb("zz:1"))
    assert tg["answers"] == [""]

    def boom(click, a, n):
        raise RuntimeError("Gmail unreachable")

    monkeypatch.setitem(router.BUTTONS, "x", Button(("x",), boom))
    router.handle_callback(cb("x:2"))
    assert tg["answers"][-1] == "Error" and tg["sent"] == ["⚠️ Action failed: Gmail unreachable"]


def test_feature_handlers(tg, monkeypatch):
    """Answers to the click and results shown under the message."""
    from assistant.features import actions, drive, followups, reminders, where
    monkeypatch.setattr(followups, "set_topic", lambda n, **kw: None)
    monkeypatch.setattr(actions, "confirm_action", lambda n, yes: "✅ done: close the follow-up")
    monkeypatch.setattr(drive.gdrive, "answer", lambda n, yes: 3)
    monkeypatch.setattr(where, "back_home", lambda: "🏠 Welcome back")
    for data in ("s:1", "c:1", "i:1", "ay:2", "dy:3", "lr:0", "rk:4"):
        router.handle_callback(cb(data))
    assert tg["answers"] == ["Paused for 3 days", "Closed", "Will not be followed", "✅ done: close the follow-up",
                             "remembering it (3 file(s), within 5 min)", "🏠 Welcome back", "ok"]
    assert tg["closed"] == ["paused for 3 days", "closed", "not followed", "✅ done: close the follow-up",
                            "remembering it (3 file(s), within 5 min)", "🏠 Welcome back", "ok"]
    router.handle_callback(cb("e:7"))
    assert tg["notified"][-1].text.startswith("Reply to the draft message") and tg["notified"][-1].reply_to == 9
    monkeypatch.setattr(reminders, "snooze", lambda n: "I will remind you at 15:00")
    router.handle_callback(cb("rs:5"))
    assert tg["closed"][-1] == "I will remind you at 15:00"


def test_memory_view_can_be_reopened(tg, monkeypatch):
    from assistant.features import facts
    monkeypatch.setattr(facts, "category_view", lambda n: base.Message(f"category {n}"))
    router.handle_callback(cb("fm:100"))
    router.handle_callback(cb("fm:100"))
    assert [m.text for m in tg["notified"]] == ["category 100", "category 100"] and "Already done" not in tg["answers"]


def test_command_menu_in_the_users_language(cfg, monkeypatch):
    menu = router.menu()
    names = [m["command"] for m in menu]
    assert names[-1] == "help" and {"voice", "name", "followups", "cost"} <= set(names)
    assert all(router.MENU_NAME.match(n) and 0 < len(m["description"]) <= 256 for n, m in zip(names, menu, strict=True))
    assert {c.names[0] for c in commands.COMMANDS if c.describe} >= {"/" + n for n in names[:-1]}
    monkeypatch.setattr(cfg, "LANGUAGE", "fr")
    fr_menu = {m["command"]: m["description"] for m in router.menu()}
    assert fr_menu["voix"] == "Me parler en direct" and fr_menu["aide"] and fr_menu["budget"] and "voice" not in fr_menu


def test_every_core_command_is_in_the_menu():
    assert all(c.describe for c in commands.COMMANDS if not c.names[0].startswith(("/lot", "/post")))


def test_menu_sent_at_startup(monkeypatch):
    sent = []
    monkeypatch.setattr(router.client, "api", lambda method, **p: sent.append((method, p)))
    router.publish_menu()
    assert sent[0][0] == "setMyCommands" and sent[0][1]["commands"] == router.menu()

    def down(method, **p):
        raise RuntimeError("Telegram down")

    monkeypatch.setattr(router.client, "api", down)
    router.publish_menu()  # a failure never stops the bot
