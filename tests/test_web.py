"""HTTP server (FastAPI, web/app.py): routes, status codes, bodies and headers; token compared in constant time,
Tailscale identity, refusals counted per identity, 2 questions in parallel, 15 s to receive a request, /voice/*
refused without a token."""
import json
import socket
import threading
import time

import pytest
import uvicorn
from fastapi.testclient import TestClient

from assistant.channels import voice
from assistant.extensions import Page
from assistant.web import app as api

ME = "me@example.com"


@pytest.fixture
def client(monkeypatch, cfg, tmp_path):
    monkeypatch.setattr(cfg, "ASK_TOKEN", "siri-token")
    monkeypatch.setattr(cfg, "VOICE_TOKEN", "voice-token")
    monkeypatch.setattr(cfg, "ASK_TAILSCALE_USER", ME)
    for q in (api._failures, api._all_failures, api._calls):
        q.clear()
    for name in ("voice.html", "app.js", "app.css"):
        (tmp_path / name).write_text(f"content of {name}")
    monkeypatch.setattr(api, "_STATIC_DIR", str(tmp_path))
    with TestClient(api.app) as c:
        yield c
    for q in (api._failures, api._all_failures, api._calls):
        q.clear()


def h(token: str | None = "siri-token", who: str = ME, **extra) -> dict:
    out = {"Tailscale-User-Login": who, **extra}
    if token is not None:
        out["Authorization"] = f"Bearer {token}"
    return out


def test_health_without_data(client):
    for path in ("/health", "/healthz"):
        r = client.get(path)
        assert (r.status_code, r.text) == (200, "ok")
        assert r.headers["content-type"] == "text/plain; charset=utf-8" and r.headers["cache-control"] == "no-store"


def test_unknown_routes_and_no_documentation(client):
    for path in ("/", "/docs", "/redoc", "/openapi.json", "/ask", "/voice/session", "/unknown"):
        r = client.get(path)
        assert (r.status_code, r.text) == (404, "not found"), path
    r = client.post("/unknown", content="x", headers={"Accept": "application/json"})
    assert r.status_code == 404 and r.content == b'{"answer": "not found"}'
    assert client.post("/voice", content="x").text == "not found"


def test_ask_answers(client, monkeypatch):
    asked = []
    monkeypatch.setattr(api, "ask", lambda text, channel: asked.append((text, channel)) or "Tomorrow: dentist.")
    r = client.post("/ask", content=json.dumps({"text": "  what do\n I have tomorrow?"}), headers=h())
    assert (r.status_code, r.text) == (200, "Tomorrow: dentist.")
    assert r.headers["content-type"] == "text/plain; charset=utf-8" and r.headers["cache-control"] == "no-store"
    assert asked == [("what do I have tomorrow?", "siri")]
    r = client.post("/ask", content=json.dumps({"text": "and after that?"}), headers=h(Accept="application/json"))
    assert r.content == json.dumps({"answer": "Tomorrow: dentist."}, ensure_ascii=False).encode()
    assert r.headers["content-type"] == "application/json; charset=utf-8"
    assert client.post("/ask", content="plain text", headers=h()).status_code == 200  # body not JSON: the text
    assert asked[-1] == ("plain text", "siri")


def test_ask_time_zone_from_the_shortcut(client, monkeypatch):
    seen = []
    monkeypatch.setattr(api, "ask", lambda text, channel: "ok")
    monkeypatch.setattr(api.where, "report", lambda tz, city: seen.append((tz, city)))
    client.post("/ask", content=json.dumps({"text": "q", "tz": " Europe/Paris ", "city": "Paris"}), headers=h())
    client.post("/ask", content=json.dumps({"text": "q", "tz": "x" * 64}), headers=h())  # too long: ignored
    assert seen == [("Europe/Paris", "Paris")]


def test_ask_invalid_bodies(client, monkeypatch):
    monkeypatch.setattr(api, "ask", lambda text, channel: pytest.fail("no question to the brain"))
    r = client.post("/ask", content=b"", headers=h())
    assert (r.status_code, r.text) == (400, "Empty or too long question.")
    r = client.post("/ask", content=b"x" * (api.MAX_BODY + 1), headers=h())
    assert (r.status_code, r.text) == (400, "Empty or too long question.")
    r = client.post("/ask", content=json.dumps({"question": "wrong key"}), headers=h())
    assert (r.status_code, r.text) == (400, "I didn't receive a question.")


def test_ask_refusal_and_blocking_per_identity(client, monkeypatch):
    monkeypatch.setattr(api, "ask", lambda text, channel: "ok")
    body = json.dumps({"text": "q"})
    assert client.post("/ask", content=body, headers=h(token=None)).status_code == 401
    assert client.post("/ask", content=body, headers=h(token="voice-token")).status_code == 401  # not the right token
    r = client.post("/ask", content=body, headers=h(who="other@example.com"))
    assert (r.status_code, r.text) == (401, "Access denied.")
    for _ in range(api.MAX_FAILURES):
        client.post("/ask", content=body, headers=h(token="wrong", who="intruder@github"))
    r = client.post("/ask", content=body, headers=h(who="intruder@github"))  # blocked, even with the right token
    assert (r.status_code, r.text) == (429, "Too many refused attempts: try again in an hour.")
    assert client.post("/ask", content=body, headers=h()).status_code == 200  # the user is not blocked


def test_ask_without_a_configured_token_refuses_everything(client, monkeypatch, cfg):
    monkeypatch.setattr(cfg, "ASK_TOKEN", "")
    assert client.post("/ask", content=json.dumps({"text": "q"}), headers=h(token="")).status_code == 401


def test_ask_limits(client, monkeypatch, cfg):
    monkeypatch.setattr(api, "ask", lambda text, channel: "ok")
    monkeypatch.setattr(cfg, "ASK_PER_HOUR", 2)
    body = json.dumps({"text": "q"})
    assert [client.post("/ask", content=body, headers=h()).status_code for _ in range(3)] == [200, 200, 429]
    api._calls.clear()

    class Busy:  # two questions already running
        def acquire(self, timeout):
            assert timeout == 30
            return False

    monkeypatch.setattr(api, "_busy", Busy())
    r = client.post("/ask", content=body, headers=h())
    assert (r.status_code, r.text) == (503, "I'm busy, try again in a moment.")


def test_at_most_two_questions_in_parallel():
    assert api._busy._value == 2  # threading.Semaphore(2), shared by /ask and /voice/ask


def test_voice_page(client):
    r = client.get("/voice", headers={"Tailscale-User-Login": "other@example.com"})
    assert (r.status_code, r.text) == (401, "Access denied.")
    for path, name, ctype in (("/voice", "voice.html", "text/html"), ("/voice/app.js", "app.js", "text/javascript"),
                              ("/voice/app.css", "app.css", "text/css")):
        r = client.get(path, headers={"Tailscale-User-Login": ME})
        assert (r.status_code, r.text) == (200, f"content of {name}")
        assert r.headers["content-type"] == f"{ctype}; charset=utf-8"
        assert r.headers["content-security-policy"] == (
            "default-src 'none'; script-src 'self'; style-src 'self'; "
            "connect-src 'self' https://api.openai.com wss://generativelanguage.googleapis.com; "
            "media-src 'self' blob: mediastream:; img-src 'self' data:; manifest-src 'self'; base-uri 'none'; "
            "form-action 'none'; frame-ancestors 'none'")
        assert r.headers["x-content-type-options"] == "nosniff" and r.headers["referrer-policy"] == "no-referrer"
        assert r.headers["cache-control"] == "no-store"


def test_voice_routes(client, monkeypatch):
    calls = []
    monkeypatch.setattr(voice, "start", lambda: {"session_id": 7, "client_secret": "ek"})
    monkeypatch.setattr(voice, "ask", lambda sid, q: calls.append(("ask", sid, q)) or "Answer.")
    monkeypatch.setattr(voice, "heartbeat", lambda sid, frm, turns, usage: {"elapsed": 3, "turns": len(turns)})
    monkeypatch.setattr(voice, "end", lambda sid: calls.append(("end", sid)))
    hv = h(token="voice-token")
    r = client.post("/voice/session", content="{}", headers=hv)
    assert r.status_code == 200 and r.json() == {"session_id": 7, "client_secret": "ek"}
    assert r.headers["content-type"] == "application/json; charset=utf-8"
    r = client.post("/voice/ask", content=json.dumps({"session_id": 7, "question": "q"}), headers=hv)
    assert r.content == b'{"answer": "Answer."}'
    r = client.post("/voice/end", content=json.dumps({"session_id": 7, "turns": [{"a": 1}]}), headers=hv)
    assert r.json() == {"elapsed": 3, "turns": 1, "ended": True} and calls[-1] == ("end", 7)
    r = client.post("/voice/log", content=json.dumps({"session_id": "x"}), headers=hv)
    assert r.status_code == 400 and r.json() == {"error": "Invalid request."}
    r = client.post("/voice/other", content="{}", headers=hv)
    assert r.status_code == 404 and r.json() == {"error": "not found"}
    assert client.post("/voice/session", content="[]", headers=hv).status_code == 400  # not a JSON object
    assert client.post("/voice/session", headers=hv).status_code == 400  # no body

    def refused():
        raise voice.VoiceError("daily cap reached")

    monkeypatch.setattr(voice, "start", refused)
    r = client.post("/voice/session", content="{}", headers=hv)
    assert r.status_code == 409 and r.json() == {"error": "daily cap reached"}


def test_voice_open_then_pass(client, monkeypatch):
    from assistant.features import voice_access
    monkeypatch.setattr(voice, "start", lambda: {"session_id": 7, "client_secret": "ek"})
    monkeypatch.setattr(voice, "copy", lambda sid, text: f"sent {sid} {text}")
    code = voice_access.new_code()
    r = client.post("/voice/open", content=json.dumps({"code": code}), headers=h(token=None))
    assert r.status_code == 200
    page = r.json()["token"]
    assert client.post("/voice/session", content="{}", headers=h(token=page)).status_code == 200
    r = client.post("/voice/copy", content=json.dumps({"session_id": 7, "text": "hi"}), headers=h(token=page))
    assert r.json() == {"answer": "sent 7 hi"}
    # the code was used once; another identity is refused even with a fresh code; refusals are counted
    r = client.post("/voice/open", content=json.dumps({"code": code}), headers=h(token=None))
    assert r.status_code == 401 and "/voice" in r.json()["error"]
    r = client.post("/voice/open", content=json.dumps({"code": voice_access.new_code()}),
                    headers=h(token=None, who="other@example.com"))
    assert r.status_code == 401
    assert client.post("/voice/session", content="{}", headers=h(token=page, who="other@example.com")).status_code == 401
    assert client.post("/voice/open", content="[]", headers=h(token=None)).status_code == 400
    assert len(api._failures) >= 2


def test_voice_refused_without_a_token(client, monkeypatch, cfg):
    monkeypatch.setattr(voice, "start", lambda: pytest.fail("never without a token"))
    for headers in (h(token=None), h(token="siri-token"), h(token="voice-token", who="other@example.com")):
        r = client.post("/voice/session", content="{}", headers=headers)
        assert r.status_code == 401 and r.json() == {"error": "Access denied."}
    monkeypatch.setattr(cfg, "VOICE_TOKEN", "")  # token removed: every /voice/* route refuses
    assert client.post("/voice/session", content="{}", headers=h(token="")).status_code == 401
    from assistant.features import voice_access
    page = voice_access.new_pass()  # even a pass, and /voice/open
    assert client.post("/voice/session", content="{}", headers=h(token=page)).status_code == 401
    r = client.post("/voice/open", content=json.dumps({"code": voice_access.new_code()}), headers=h(token=None))
    assert r.status_code == 401


def test_bank_callback(client, monkeypatch, cfg):
    got, sent = [], []
    monkeypatch.setattr(api, "send", lambda text: sent.append(text))
    monkeypatch.setattr(api.banking, "finish_auth", lambda target: got.append(target) or "✅ Revolut connected.")
    r = client.get("/bank/callback?code=abc&state=s1", headers={"Tailscale-User-Login": ME})
    assert r.status_code == 200 and "Bank connected" in r.text and "Revolut connected. You can close" in r.text
    assert r.headers["content-type"] == "text/html; charset=utf-8" and r.headers["referrer-policy"] == "no-referrer"
    assert got == ["/bank/callback?code=abc&state=s1"] and sent == ["✅ Revolut connected."]
    assert client.get("/my/return?code=abc&state=s2", headers={"Tailscale-User-Login": ME}).status_code == 404
    monkeypatch.setattr(cfg, "BANK_REDIRECT", "https://vps.ts.net:8443/my/return")  # path registered at the bank
    r = client.get("/my/return?code=abc&state=s2", headers={"Tailscale-User-Login": ME})
    assert r.status_code == 200 and got[-1] == "/my/return?code=abc&state=s2"
    monkeypatch.setattr(api.banking, "finish_auth", lambda target: "Unknown link.")
    r = client.get("/bank/callback?state=x", headers={"Tailscale-User-Login": ME})
    assert r.status_code == 400 and sent[-1] == "⚠️ Bank: Unknown link."
    assert len(api._failures[ME]) == 1  # a failure counts as a refusal
    r = client.get("/my/return?code=a&state=b", headers={"Tailscale-User-Login": "intruder@github"})
    assert r.status_code == 401 and "Access denied" in r.text


# --- receive timeout (slow or silent connection) -----------------------------------------------------------
def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_silent_connection_closed(monkeypatch, cfg):
    monkeypatch.setattr(api, "READ_TIMEOUT", 0.5)
    monkeypatch.setattr(cfg, "ASK_TOKEN", "siri-token")
    monkeypatch.setattr(cfg, "ASK_TAILSCALE_USER", "")
    port = _free_port()
    server = uvicorn.Server(api.config(port))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.05)
        with socket.create_connection(("127.0.0.1", port), timeout=5) as s:  # normal request: served
            s.sendall(b"GET /healthz HTTP/1.1\r\nHost: x\r\n\r\n")
            assert s.recv(1000).startswith(b"HTTP/1.1 200")
        with socket.create_connection(("127.0.0.1", port), timeout=5) as s:  # headers never finished: closed
            s.sendall(b"POST /ask HTTP/1.1\r\nHost: x\r\n")
            t0 = time.monotonic()
            assert s.recv(1000) == b""
            assert time.monotonic() - t0 < 3
        with socket.create_connection(("127.0.0.1", port), timeout=5) as s:  # announced body never sent: closed
            s.sendall(b"POST /ask HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer siri-token\r\n"
                      b"Content-Length: 50\r\n\r\n{")
            t0 = time.monotonic()
            assert s.recv(1000) == b""
            assert time.monotonic() - t0 < 3
    finally:
        server.should_exit = True
        t.join(5)


def test_page_of_an_extension(client, tmp_path):
    """Page declared by an extension (extensions.Page): files behind the Tailscale identity, API behind its own token
    (refusals counted as for /ask)."""
    (tmp_path / "page").mkdir()
    (tmp_path / "page" / "index.html").write_text("<h1>Dashboard</h1>")
    (tmp_path / "page" / "app.js").write_text("// js")
    calls = []
    page = Page(path="/sample", directory=tmp_path / "page",
                files={"index.html": "text/html; charset=utf-8", "app.js": "text/javascript; charset=utf-8"},
                token=lambda: "dashboard-token", api=lambda a, d: calls.append((a, d)) or (
                    {"error": "Invalid status."} if a == "status" else {"drafts": []}))
    if not any(getattr(r, "path", "") == "/sample" for r in api.app.routes):
        api._page_routes(page)
    r = client.get("/sample", headers=h(None))
    assert r.status_code == 200 and "Dashboard" in r.text and "connect-src 'self'" in r.headers["content-security-policy"]
    assert client.get("/sample/app.js", headers=h(None)).headers["content-type"].startswith("text/javascript")
    assert client.get("/sample", headers=h(None, who="autre@example.com")).status_code == 401
    r = client.post("/sample/api/list", content="{}", headers=h("dashboard-token"))
    assert (r.status_code, r.json()) == (200, {"drafts": []})
    assert client.post("/sample/api/status", content='{"id": 1}', headers=h("dashboard-token")).status_code == 400
    for token in ("voice-token", "siri-token", None):  # each page has its own token
        assert client.post("/sample/api/list", content="{}", headers=h(token)).status_code == 401
    assert calls == [("list", {}), ("status", {"id": 1})]
