"""Name and voice of the assistant, chosen from Telegram (features/profile.py)."""
from assistant.channels import voice
from assistant.features import profile


class _Store:
    """settings table in memory (db.conn / db.app_settings replaced)."""

    def __init__(self):
        self.data = {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _db(monkeypatch, **values):
    store = _Store()
    store.data.update(values)
    monkeypatch.setattr(profile.db, "conn", lambda: store)
    monkeypatch.setattr(profile.db.app_settings, "get", lambda c, key, default=None: store.data.get(key, default))
    monkeypatch.setattr(profile.db.app_settings, "put", lambda c, key, value: store.data.__setitem__(key, value))
    return store.data


def test_voice_by_gender_and_provider(monkeypatch, cfg):
    _db(monkeypatch)
    monkeypatch.setattr(cfg, "VOICE_GENDER", "male")
    assert profile.voice_name("gemini") == "achird" and profile.voice_name("openai") == "cedar"
    monkeypatch.setattr(cfg, "VOICE_GENDER", "nonsense")
    assert profile.voice_name("gemini") == "sulafat"


def test_forced_voice_until_a_choice_on_telegram(monkeypatch, cfg):
    data = _db(monkeypatch)
    monkeypatch.setattr(cfg, "GEMINI_VOICE", "kore")
    assert profile.voice_name("gemini") == "kore"
    data["voice_gender"] = "male"
    assert profile.voice_name("gemini") == "achird"


def test_voice_buttons(monkeypatch, cfg):
    data = _db(monkeypatch)
    acks = []

    class Click:
        message_id = 1

        def ack(self, text=""):
            acks.append(text)

        def close(self, status):
            raise AssertionError("buttons stay")

        def again(self):
            acks.append("again")

    profile._choose_voice(Click(), "vg", 1)
    assert data["voice_gender"] == "male" and acks == ["Male voice from the next call", "again"]
    assert profile.voice_buttons() == [("Female voice", "vg:0"), ("✓ Male voice", "vg:1")]


def test_name(monkeypatch, cfg):
    data = _db(monkeypatch)
    sent = []
    monkeypatch.setattr(profile, "notify", lambda m: sent.append(m.text))
    monkeypatch.setattr(cfg, "ASSISTANT_NAME", "Wardo")
    profile._cmd_name(["Friday"])
    assert data["assistant_name"] == "Friday" and cfg.ASSISTANT_NAME == "Friday" and "thanks Friday" in sent[-1]
    for bad in (["<b>x</b>"], ["a" * 30], ["-x"]):
        profile._cmd_name(bad)
        assert "does not suit" in sent[-1] and cfg.ASSISTANT_NAME == "Friday"
    assert profile.set_name("Jean-Claude") == "Jean-Claude" and profile.set_name("Élodie") == "Élodie"
    monkeypatch.setattr(cfg, "ASSISTANT_NAME", "Wardo")
    profile.load()
    assert cfg.ASSISTANT_NAME == "Élodie"


def test_hang_up_with_any_name(monkeypatch, cfg):
    monkeypatch.setattr(voice, "briefing", lambda: "")
    monkeypatch.setattr(cfg, "ASSISTANT_NAME", "Friday")
    instr = voice._instructions()
    assert "Your name is Friday" in instr and "with any name or none" in instr
