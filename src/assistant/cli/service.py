"""`python -m assistant run`: the service. Threads: Telegram (long polling), archive and facts (long tasks, resumed
on their own), HTTP server (if a token or the bank is configured); the main thread runs the scheduler
(scheduler.py) which launches the periodic tasks of the connectors and features. SIGTERM (docker stop): clean
shutdown (nothing new is launched, a few seconds to finish the running tasks)."""
import logging
import signal
import sys
import threading
import time
from typing import Any

from .. import clock, db
from ..channels import voice
from ..channels.telegram import router
from ..channels.telegram.outbox import send
from ..connectors import registry
from ..connectors.base import Job
from ..features import alerts, archive, banking, facts, history, jobs, profile
from ..i18n import t
from ..llm.costs import BudgetExceeded
from ..scheduler import Scheduler
from ..settings import settings
from ..web import app as web

log = logging.getLogger("assistant")

_alert_lock = threading.Lock()
_last_alert = 0.0
FAILS_BEFORE_ALERT = 3        # failures in a row before the alert: a single failure is often transient (network, IMAP)
_fails: dict[str, int] = {}   # task -> consecutive failures (reset at the first successful run)


def alert(text: str):
    """Error reported on Telegram, at most once an hour."""
    global _last_alert
    with _alert_lock:
        if time.time() - _last_alert <= 3600:
            return
        _last_alert = time.time()
    try:
        send(t("⚠️ assistant: {text}", text=text[:500]))
    except Exception:
        log.exception("telegram alert")


def budget_alert(e: Exception):
    """Spending cap reached: a single message per day."""
    with db.conn() as c:
        if db.sync_state.get(c, "llm", key="budget_alert") == clock.home_today().isoformat():
            return
        db.sync_state.put(c, "llm", key="budget_alert", value=clock.home_today().isoformat())
    try:
        send(f"💸 {e}")
    except Exception:
        log.exception("budget alert")


def on_error(job: Job, e: Exception) -> None:
    """Each task is independent: a failure (Gmail, Claude API...) does not stop the others; it resumes at the
    next run (transient error: nothing is skipped). Alert only after FAILS_BEFORE_ALERT failures in a row
    of the same task (all run every 5 min: about 15 min of outage), then at most once an hour."""
    if isinstance(e, BudgetExceeded):
        log.warning("%s paused: %s", job.name, e)
        budget_alert(e)
        return
    with _alert_lock:
        n = _fails[job.name] = _fails.get(job.name, 0) + 1
    log.error("%s (failure %d in a row)", job.name, n, exc_info=e)
    if n >= FAILS_BEFORE_ALERT:
        alert(t("{job} ({n} failures in a row): {error}", job=job.name, n=n, error=f"{type(e).__name__}: {e}"))


def on_result(job: Job, n: Any) -> None:
    with _alert_lock:
        _fails.pop(job.name, None)
    if isinstance(n, int) and not isinstance(n, bool) and n:
        log.info("%s: %d", job.name, n)


def all_jobs() -> list[Job]:
    """Periodic tasks: connectors (registry), features, live voice (calls left open, page closed)."""
    voice_job = Job("voice calls", lambda emit: voice.tick(), order=90)
    return sorted([*registry.jobs(), *jobs.jobs(), voice_job], key=lambda j: j.order)


def beat() -> None:
    """Healthcheck heartbeat: "the scheduler is running", not "all is well" (a Claude API outage must not make
    the container unhealthy: the 06:00 deployment would roll back for nothing)."""
    with open(settings.HEARTBEAT, "w") as f:
        f.write(str(time.time()))


def archive_loop():
    """History of the first start (features/history: announce, recent follow-ups, then it requests the archive and
    the facts), the requested archive (python -m assistant archive N) after a restart or a failure, then the
    initial pass of learned facts (python -m assistant facts-import). Long tasks (hours): outside the scheduler's
    pool. A pause of the history stops them where they are."""
    while True:
        try:
            history.history_job()
        except history.Paused:
            log.info("history paused by the user")
        except Exception as e:
            log.warning("history waiting (%s: %s), retrying in 10 min", type(e).__name__, str(e)[:200])
        if history.is_paused():
            time.sleep(600)
            continue
        try:
            st = archive.archive_job(stop=history.check_paused)
            if st:
                log.info("archive done: %s", st)
                send(t("🗄 History archive done: {archived} emails memorized, {indexed} indexed, {chunks} passages, "
                       "{errors} error(s), {cost} $.", archived=st["archives"], indexed=st["indexes"],
                       chunks=st["passages"], errors=st["erreurs"], cost=st.get("cout_usd", 0)))
        except history.Paused:
            log.info("archive paused by the user")
        except Exception as e:
            log.warning("archive interrupted (%s: %s), resuming in 10 min", type(e).__name__, e)
        try:
            st = facts.import_job()
            if st:
                log.info("learned facts: %s", st)
                send(facts.import_message(st))
        except Exception as e:
            log.warning("learned facts interrupted (%s: %s), resuming in 10 min", type(e).__name__, e)
        time.sleep(600)


def run() -> None:
    profile.load()  # name chosen on Telegram (/name), before any message
    log.info("starting (%s, polling every %ss, review at %sh)", settings.GMAIL_USER, settings.POLL_SECONDS,
             settings.REVIEW_HOUR)
    sched = Scheduler(all_jobs(), emit=alerts.handle, default_every=settings.POLL_SECONDS, on_error=on_error,
                      on_result=on_result, beat=beat)
    # docker stop (SIGTERM): nothing new is launched; running tasks have a few seconds to finish
    signal.signal(signal.SIGTERM, lambda *_: sched.stop())
    threading.Thread(target=router.loop, daemon=True, name="telegram").start()
    threading.Thread(target=archive_loop, daemon=True, name="archive").start()
    if settings.ASK_TOKEN or settings.VOICE_TOKEN or banking.bank.configured():
        threading.Thread(target=web.serve, daemon=True, name="api").start()
    sched.run()
    log.info("shutdown requested: %d task(s) running", len(sched.running))
    sched.wait_idle(5)
    sys.exit(0)  # running transaction rolled back, pool closed by atexit
