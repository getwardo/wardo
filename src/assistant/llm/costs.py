"""Costs of the models and of the pay-per-use APIs: prices, `llm_usage` log, daily budget (circuit breaker),
common errors (LLMError, BudgetExceeded) and transient failures (`transient`).

Provider-independent: a provider (provider.py) counts its calls through `log_call` (uncached input tokens,
output tokens, written to and read from the cache) and declares its own transient failures (`TRANSIENT_CHECKS`).
"""
import imaplib
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

import httpx
import psycopg

from .. import clock, db, extensions
from ..i18n import t
from ..settings import settings

log = logging.getLogger("assistant.llm")


class LLMError(RuntimeError):
    pass


class BudgetExceeded(RuntimeError):
    """Today's spending cap reached: background work waits for the next day (or /budget)."""


# Never blocked by the cap (but counted): what the user asks for themselves, and the morning review.
BUDGET_EXEMPT = {"chat", "chat_deep", "draft", "review"}  # plus those of the extensions (exempt())
_budget = {"at": 0.0, "cost": 0.0, "limit": 0.0}

CACHE_WRITE, CACHE_READ = 1.25, 0.1  # prompt caching (TTL 5 min): write and read, as a share of the input price


@dataclass(frozen=True)
class Usage:
    """Tokens of a call: uncached input, output, written to the cache, read from the cache; requests of the server
    tools (web searches and pages)."""
    input: int = 0
    output: int = 0
    cache_write: int = 0
    cache_read: int = 0
    web_searches: int = 0
    web_fetches: int = 0


def token_cost(model: str, i, o, cw=0, cr=0) -> float:
    """$ for input tokens (uncached), output tokens, tokens written to the cache and read from the cache."""
    pi, po = settings.PRICES.get(model, (0, 0))
    return (float(i) * pi + float(cw or 0) * pi * CACHE_WRITE + float(cr or 0) * pi * CACHE_READ
            + float(o) * po) / 1e6


def cost_of(model: str, usage: Usage) -> float:
    return token_cost(model, usage.input, usage.output, usage.cache_write, usage.cache_read)


def row_cost(r: dict) -> tuple[float, str]:
    """Cost ($) and label of an llm_usage row grouped by model (keys model, calls, i, o, cw, cr).
    Shared by /cost and the circuit breaker."""
    m, i, o, cw, cr = r["model"], float(r["i"] or 0), float(r["o"] or 0), float(r["cw"] or 0), float(r["cr"] or 0)
    if m == "web:search":  # web searches (conversation, bank): 10 $ / 1,000
        cost = i * settings.WEB_SEARCH_PRICE
        return cost, t("web searches: {n:.0f} ≈ {cost:.2f} $", n=i, cost=cost)
    if m in api_prices():  # external APIs billed per request (flights, parcels): input_tokens = requests
        cost = i * api_prices()[m]
        return cost, t("{api}: {n:.0f} requests ≈ {cost:.2f} $", api=m[4:], n=i, cost=cost)
    if m.startswith("stt:"):  # transcription: input_tokens = seconds of audio
        cost = i / 60 * settings.STT_PRICES.get(m[4:], settings.STT_PRICE_PER_MIN)
        return cost, t("transcription {model}: {calls} times, {mins:.1f} min ≈ {cost:.2f} $", model=m[4:],
                       calls=r.get("calls", 0), mins=i / 60, cost=cost)
    if m.startswith("rt:"):  # real-time voice (live voice page): rt:<model>:<audio|text>
        name, _, kind = m[3:].rpartition(":")
        pi, pc, po = settings.RT_PRICES.get(name, {}).get(kind, (0, 0, 0))
        cost = (i * pi + cr * pc + o * po) / 1e6
        return cost, t("voice {model} ({kind}): {i:,.0f} / {o:,.0f} tokens (cache: {cr:,.0f}) ≈ {cost:.2f} $",
                       model=name, kind=kind, i=i + cr, o=o, cr=cr, cost=cost)
    cost = token_cost(m, i, o, cw, cr)
    cache = t(" (cache: {cr:,.0f} read, {cw:,.0f} written)", cr=cr, cw=cw) if cr or cw else ""
    return cost, t("{model}: {calls} calls, {i:,.0f} / {o:,.0f} tokens{cache} ≈ {cost:.2f} $", model=m,
                   calls=r.get("calls", 0), i=i, o=o, cache=cache, cost=cost)


def total_cost(c) -> float:
    """Cumulative cost of all the calls ($): caps of the imports (archive, Drive)."""
    return sum(token_cost(r["model"], r["i"], r["o"], r["cw"], r["cr"]) for r in db.usage.totals_by_model(c))


def day_cost(c, day: date) -> float:
    """Cost of a day in $, same rules as /cost (tokens, web searches, seconds of audio, voice)."""
    return sum(row_cost(r)[0] for r in db.usage.day_by_model(c, day))


def log_call(model: str, purpose: str, u: Usage):
    """Counts a model call (tokens) in llm_usage; a counting failure does not make the call fail."""
    try:
        with db.conn() as c:
            db.usage.add_call(c, day=clock.home_today(), model=model, purpose=purpose, i=u.input, o=u.output,
                              cw=u.cache_write, cr=u.cache_read)
    except Exception:
        log.exception("usage counting")
    log.debug("%s %s: input %s, cache written %s, read %s, output %s", model, purpose, u.input, u.cache_write,
              u.cache_read, u.output)


def log_tokens(model: str, purpose: str, i: int, o: int, cr: int = 0, calls: int = 1):
    """Counts a usage outside the model providers (real-time voice...) in llm_usage."""
    if not (i or o or cr or calls):
        return
    with db.conn() as c:
        db.usage.add_tokens(c, day=clock.home_today(), model=model, purpose=purpose, calls=calls, i=i, o=o, cr=cr)


def log_count(model: str, purpose: str, n: int = 1):
    """Counts requests billed per unit (web searches, external APIs): input_tokens = number of requests."""
    if not n:
        return
    try:
        with db.conn() as c:
            db.usage.add_count(c, day=clock.home_today(), model=model, purpose=purpose, n=n)
    except Exception:
        log.exception("counting %s", model)


def log_searches(n: int, purpose: str = "bank_web"):
    log_count("web:search", purpose, n)


def daily_limit(c) -> float:
    try:
        return float(db.app_settings.get(c, "llm_budget_day", settings.LLM_DAILY_BUDGET))
    except ValueError:
        return settings.LLM_DAILY_BUDGET


def api_prices() -> dict[str, float]:
    """Price per request of the external APIs: the core's and the extensions'."""
    return {**settings.API_PRICES, **{k: v for e in extensions.loaded() for k, v in e.prices.items()}}


def exempt() -> set[str]:
    """Usages never blocked by the circuit breaker: the core's and the extensions'."""
    return BUDGET_EXEMPT | {p for e in extensions.loaded() for p in e.budget_exempt}


def check_budget(purpose: str):
    """Circuit breaker: beyond today's cap, background calls raise BudgetExceeded ("transient" error:
    nothing is skipped, everything resumes the next day or when the cap is raised)."""
    if purpose in exempt():
        return
    now = time.time()
    if now - _budget["at"] > 60:
        with db.conn() as c:
            _budget.update(at=now, cost=day_cost(c, clock.home_today()), limit=daily_limit(c))
    if _budget["cost"] >= _budget["limit"]:
        raise BudgetExceeded(t("today's spending cap reached ({cost:.2f} $ out of {limit:.2f} $): background work "
                               "(sorting, indexing, bank…) resumes tomorrow. The conversation still works. "
                               "Raise the cap: /budget 10", cost=_budget["cost"], limit=_budget["limit"]))


def reset_budget_cache():
    _budget["at"] = 0.0


# Transient failures specific to a provider (e.g. API overloaded, credit exhausted): each provider adds its
# own (provider.py, when the llm package is imported).
TRANSIENT_CHECKS: list[Callable[[BaseException], bool | None]] = []  # None: error unknown to the provider


def transient(e: BaseException) -> bool:
    """Transient failure (network, API overloaded, credit exhausted, key refused, Gmail/Postgres unreachable):
    try again later without skipping anything. Otherwise (error tied to a specific email): eventually move on."""
    if isinstance(e, BudgetExceeded):
        return True
    for check in TRANSIENT_CHECKS:
        verdict = check(e)
        if verdict is not None:
            return verdict
    return isinstance(e, (OSError, imaplib.IMAP4.error, psycopg.OperationalError, httpx.TransportError))
