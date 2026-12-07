"""Formatting of Telegram messages (the model's Markdown -> Telegram HTML)."""
from assistant.channels.telegram import client as tg
from assistant.channels.telegram.format import to_html


def test_bold_bullets_headings():
    src = "## Spending\n\nTotal: **6,894 €** per month.\n- loans: 22.7 %\n* housing: 14 %"
    assert to_html(src) == ("<b>Spending</b>\n\nTotal: <b>6,894 €</b> per month.\n• loans: 22.7 %\n"
                            "• housing: 14 %")


def test_escaping_and_links():
    assert to_html("Re: <promo> & co") == "Re: &lt;promo&gt; &amp; co"
    assert (to_html("[Tracking](https://ex.com/a?b=1&c=2) and `AF1234`")
            == '<a href="https://ex.com/a?b=1&amp;c=2">Tracking</a> and <code>AF1234</code>')


def test_no_false_bold():
    assert to_html("2 * 3 = 6 and a**b") == "2 * 3 = 6 and a**b"
    assert to_html("**not closed") == "**not closed"


def test_plain_text_fallback(monkeypatch):
    calls = []

    def api(method, **p):
        calls.append(p)
        if p.get("parse_mode"):
            raise RuntimeError("Telegram sendMessage : Bad Request: can't parse entities")
        return {"message_id": 7}

    monkeypatch.setattr(tg, "api", api)
    assert tg.send("**a < b**") == 7
    assert calls[1]["text"] == "**a < b**" and "parse_mode" not in calls[1]


def test_close_buttons_keeps_the_formatting(monkeypatch):
    calls = []
    monkeypatch.setattr(tg, "api", lambda method, **p: calls.append(p))
    ent = [{"type": "bold", "offset": 0, "length": 5}]
    tg.close_buttons(1, "done", {"text": "Total: 5 €", "entities": ent})
    assert calls[0]["text"] == "Total: 5 €\n\n→ done" and calls[0]["entities"] == ent
