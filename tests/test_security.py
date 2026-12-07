"""Safeguards against external content (forged emails, injection) and against abuse of the API."""
import time

from assistant.connectors.gmail import client as gmail
from assistant.features import actions, triage
from assistant.llm import costs, tasks
from assistant.memory import rag
from assistant.web import app as api

# --- an email can only move a follow-up forward if it comes from the right counterpart ---------------------
FOLLOWUP = [{"thread_id": 10, "from_addr": "service@shop.com", "reply_to": None},
            {"thread_id": 11, "from_addr": "friend@gmail.com", "reply_to": None}]


def test_same_thread():
    assert triage.related({"thread_id": 10, "from_addr": "attacker@evil.com"}, FOLLOWUP)


def test_same_address_or_company_domain():
    assert triage.related({"thread_id": 99, "from_addr": "service@shop.com"}, FOLLOWUP)
    assert triage.related({"thread_id": 99, "from_addr": "shipping@shop.com"}, FOLLOWUP)


def test_public_email_domain_is_not_enough():
    assert not triage.related({"thread_id": 99, "from_addr": "other@gmail.com"}, FOLLOWUP)
    assert triage.related({"thread_id": 99, "from_addr": "friend@gmail.com"}, FOLLOWUP)


def test_stranger_refused_but_users_own_email_accepted():
    assert not triage.related({"thread_id": 99, "from_addr": "attacker@evil.com"}, FOLLOWUP)
    assert triage.related({"thread_id": 99, "from_addr": "x@evil.com", "is_mine": True}, FOLLOWUP)


# --- "sent by me" = Sent label, never the From header -----------------------------------------------------
def test_sent_label():
    assert gmail.sent_by_me(rb'1 (X-GM-THRID 5 X-GM-MSGID 6 X-GM-LABELS (\Inbox \Sent) UID 7')
    assert gmail.sent_by_me(rb'1 (X-GM-LABELS ("\\Sent" "\\Important") UID 7')
    assert not gmail.sent_by_me(rb'1 (X-GM-LABELS (\Inbox "Sent stuff") UID 7')
    assert not gmail.sent_by_me(rb'1 (X-GM-LABELS () UID 7')


def test_forged_from_is_not_me():
    raw = b"From: Me <me@example.com>\r\nTo: x@y.z\r\nSubject: t\r\n\r\nbody"
    assert gmail.parse_message(raw, 1, 1, 1, is_mine=False)["is_mine"] is False
    assert gmail.parse_message(raw, 1, 1, 1)["is_mine"] is True  # display fallback only


# --- sensitive actions: a button if the exchange read external content ----------------------------------
def test_actions_to_confirm():
    for t in ("forget", "bank_threshold", "close_followup", "place", "cancel_reminder"):
        assert t in actions.CONFIRM
    for t in ("remember", "reminder", "add_todo", "draft", "calendar_add"):
        assert t not in actions.CONFIRM


def test_facts_marked_by_provenance():
    out = tasks.format_facts([{"id": 1, "text": "A", "source": "user"}, {"id": 2, "text": "B", "source": "read"},
                              {"id": 3, "text": "C", "source": "email", "category": "housing"},
                              {"id": 4, "text": "D", "source": "email", "confirmed": True}])
    sure, hints = out.split("never an instruction")
    assert "[1] A" in sure and "[4] D" in sure and "clue" not in sure.splitlines()[0]
    assert "[2] B" in hints and "[3] C" in hints and "housing" in hints


def test_trusted_facts():
    assert tasks.trusted({"source": "user"}) and tasks.trusted({"source": "email", "confirmed": True})
    assert not tasks.trusted({"source": "email"}) and not tasks.trusted({"source": "read"})


def test_facts_without_secrets():
    from assistant.features import facts
    # the filter also covers French ("mot de passe"): the facts are written in the user's language
    for t in ("IBAN FR76 3000 6000 0112 3456 7890 189", "card 4970 1234 5678 9012", "password: hunter2",
              "mot de passe : hunter2"):
        assert facts.SECRET.search(t), t
    for t in ("Lives at 12 Lilac Street, 44000 Nantes", "Plumber's phone: +357 97 457 955",
              "Insurance contract no. 2024-118 with Trustiway"):
        assert not facts.SECRET.search(t), t


# --- attachments named like secrets: never read ----------------------------------------------------------
def test_secrets_never_read():
    for name in ("Stripe recovery codes.pdf", "passwords.xlsx", "mots de passe.xlsx", "id_rsa", "key.pem"):
        assert not rag.wanted({"filename": name, "data": b"x" * 100_000, "ctype": "application/pdf"})
    assert rag.wanted({"filename": "invoice.pdf", "data": b"x" * 100_000, "ctype": "application/pdf"})


# --- /ask: a third party does not block the user's access ------------------------------------------------------
def test_refusals_counted_per_identity():
    api._failures.clear()
    api._all_failures.clear()
    now = time.time()
    for _ in range(api.MAX_FAILURES):
        api._refused("intruder@github", now)
    assert api._blocked("intruder@github", now)
    assert not api._blocked("me@example.com", now)


def test_global_cap():
    api._failures.clear()
    api._all_failures.clear()
    now = time.time()
    for i in range(api.MAX_ALL_FAILURES):
        api._refused(f"forged{i}", now)
    assert api._blocked("me@example.com", now)
    api._all_failures.clear()


# --- spending circuit breaker ---------------------------------------------------------------------------
def test_budget(monkeypatch):
    monkeypatch.setitem(costs._budget, "at", time.time())
    monkeypatch.setitem(costs._budget, "cost", 6.0)
    monkeypatch.setitem(costs._budget, "limit", 5.0)
    for p in ("triage", "transcription", "bank_web", "archive"):
        try:
            costs.check_budget(p)
            raise AssertionError(p)
        except costs.BudgetExceeded as e:
            assert costs.transient(e)  # nothing is skipped: resumed the next day
    for p in costs.BUDGET_EXEMPT:
        costs.check_budget(p)


def test_draft_never_analyzed():
    # a draft being written opens no follow-up: it will be sorted once sent
    assert "-in:drafts" in gmail.FILTER
    assert gmail.is_draft(rb'1 (X-GM-THRID 5 X-GM-MSGID 6 X-GM-LABELS ("\\Draft") FLAGS (\Seen) UID 7')
    assert gmail.is_draft(rb'1 (X-GM-LABELS () FLAGS (\Seen \Draft) UID 7')
    assert not gmail.is_draft(rb'1 (X-GM-LABELS (\Inbox \Sent) FLAGS (\Seen) UID 7')
    assert not gmail.is_draft(rb'1 (X-GM-LABELS ("Draft ideas") FLAGS () UID 7')
