"""One function per subcommand (arguments: argparse.Namespace, see cli/__init__.py). Before each: required settings
checked (`require`) and migrations applied."""
import json
import logging
import os
import sys
import time

from .. import db
from ..channels.telegram import client as tg
from ..channels.telegram.outbox import send
from ..connectors import registry
from ..connectors.bank import categorize
from ..connectors.gdrive import client as gdrive
from ..features import archive as archive_mod
from ..features import facts, triage
from ..features import review as review_mod
from ..i18n import t
from ..llm import tasks
from ..settings import require, settings
from . import service

log = logging.getLogger("assistant")


def run(args) -> None:
    require()  # "Missing variable: X"
    db.migrate()
    service.run()


def health(args) -> None:
    """Same rule as __main__ (which handles it without loading this package): heartbeat younger than 3 intervals."""
    try:
        age = time.time() - os.path.getmtime(settings.HEARTBEAT)
    except OSError:
        sys.exit(1)
    sys.exit(0 if age < settings.POLL_SECONDS * 3 else 1)


def migrate(args) -> None:
    """Schema migrations (also done at the start of each command); --status: status only."""
    require("ASSISTANT_DB_PASSWORD")
    if args.status:
        print(db.migrate_status())
    else:
        done = db.migrate()
        print("Migrations applied: " + ", ".join(done) if done else "Database up to date.")


def check(args) -> None:
    """Tests the connections without reading any email (connectors: registry)."""
    require()
    ok = True
    try:
        db.migrate()
        print("postgres : ok")
    except Exception as e:
        ok = False
        print(f"postgres : FAILED {type(e).__name__}: {e}")
    for conn in registry.CONNECTORS:
        for st in conn.status():
            ok = ok and st.ok
            print(f"{st.label} : {st.text}")
        if conn.name == "gmail":  # the model right after Gmail
            try:
                model, i, o = tasks.PROVIDER.ping(settings.MODEL_TRIAGE)
                print(f"anthropic : ok ({model}, {i}+{o} tokens)")
            except Exception as e:
                ok = False
                print(f"anthropic : FAILED {type(e).__name__}: {str(e)[:300]}")
    try:
        me = tg.api("getMe")
        send(t("👋 I'm your assistant. Connection checked; I'll soon start reading your emails. "
               "/help for the commands."))
        print(f"telegram : ok (@{me['username']}, message sent)")
    except Exception as e:
        ok = False
        print(f"telegram : FAILED {type(e).__name__}: {e}")
    print("Setup of each service: docs/CONNECTORS.md")
    sys.exit(0 if ok else 1)


def drive_inventory(args) -> None:
    """Reads the metadata only: nothing written, nothing downloaded."""
    require()
    print(gdrive.inventory())


def drive_import(args) -> None:
    """Sets the scope; the service does the import (and resumes it after a failure)."""
    require()
    db.migrate()
    folders, never = list(args.folders), list(args.never)
    with db.conn() as c:
        old = db.app_settings.get(c, "drive_scope")
    if not folders and old:  # e.g. restart after a budget pause: same scope
        old = json.loads(old)
        folders = [x["name"] for x in old["roots"]]
        never = never or [x["name"] for x in old["never"]]
    if not folders:
        sys.exit("Give at least one folder (path from the root of My Drive, or \"root\" for the root).")
    print(gdrive.set_scope(folders, never, args.budget))


def facts_import(args) -> None:
    """Initial pass of learned facts: the service does it (and resumes it)."""
    require()
    db.migrate()
    if args.estimate:
        print(facts.estimate())
        return
    print(facts.schedule(args.budget))


def bank_refine(args) -> None:
    """Completes the categorization without redoing what is already categorized."""
    require()
    db.migrate()
    print(categorize.refine())


def bank_reclassify(args) -> None:
    """Redoes EVERYTHING (paid, keeps the user's corrections): prefer bank-refine."""
    require()
    db.migrate()
    print(categorize.reclassify())


def backfill(args) -> None:
    require()
    db.migrate()
    n = triage.backfill(args.days)
    log.info("backfill done: %d emails analysed", n)


def archive(args) -> None:
    require()
    db.migrate()
    archive_mod.schedule_archive(args.days)
    st = archive_mod.archive_job()  # if the service already does it, it will finish it (and resume it after a restart)
    print(st or "Archive already running (or finished) in the service: see the logs.")


def review(args) -> None:
    require()
    db.migrate()
    review_mod.morning_review(manual=True)
