"""Command line: `python -m assistant <command>` (argparse; `python -m assistant -h` for the help).

One function per subcommand (cli/commands.py); `run` is the service (cli/service.py). `health` (Docker healthcheck)
is handled by __main__ without loading this package; it is declared here for the help.
"""
import argparse
import logging
import sys

from .. import extensions
from ..channels import base as channels
from ..channels.telegram.notifier import NOTIFIER
from . import commands

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):  # unknown command or option: usage + message, exit code 1
        self.print_usage(sys.stderr)
        sys.exit(f"{self.prog}: {message}")


def parser() -> argparse.ArgumentParser:
    p = _Parser(prog="wardo",
                description="Wardo, a self-hosted personal assistant (emails, calendar, documents, bank, voice).")
    sub = p.add_subparsers(dest="cmd", metavar="<command>", parser_class=_Parser)

    def cmd(name: str, fn, help: str, aliases: tuple[str, ...] = (), **kw) -> argparse.ArgumentParser:
        """Adds subcommand `name` (also reachable by its `aliases`); `args.cmd` is always `name`."""
        sp = sub.add_parser(name, help=help, description=help, aliases=list(aliases), **kw)
        sp.set_defaults(func=fn, cmd=name)
        return sp

    cmd("run", commands.run, "the service (Telegram, scheduler, HTTP server); default command")
    sp = cmd("setup", commands.setup, "interactive setup: questions, keys tested, answers written into .env "
                                      "(run it with ./wardo setup)")
    sp.add_argument("section", nargs="?", default="core", choices=["core", "google", "bank", "voice"])
    sp.add_argument("--env", default="/setup/.env", help="the .env file to fill in")
    cmd("pair", commands.pair, "Telegram pairing link (who the assistant obeys)")
    cmd("bank-key", commands.bank_key, "key for Enable Banking: created once in the data volume, certificate printed")
    cmd("health", commands.health, "Docker healthcheck: is the scheduler running? (exit code 0 or 1)")
    cmd("check", commands.check, "tests the connections (Postgres, Gmail, model, Google, bank, flights, parcels, "
                                 "Telegram); sends a test message on Telegram")
    sp = cmd("migrate", commands.migrate, "applies the schema migrations (also done at startup)")
    sp.add_argument("--status", action="store_true", help="migration status only, nothing is applied")
    sp = cmd("backfill", commands.backfill, "sorts recent emails once, without notification (ongoing follow-ups)")
    sp.add_argument("days", nargs="?", type=int, default=60, metavar="days", help="days back (60 by default)")
    sp = cmd("archive", commands.archive, "memorizes the history (summary, indexing); done and resumed by the service")
    sp.add_argument("days", nargs="?", type=int, default=730, metavar="days", help="days back (730 by default)")
    cmd("review", commands.review, "immediate morning review")
    cmd("drive-inventory", commands.drive_inventory, "Drive inventory (metadata only, nothing written)")
    sp = cmd("drive-import", commands.drive_import, "sets the Drive scope; the service does the import",
             epilog="e.g. drive-import root Home \"Papers/Taxes\" --never Accounting \"Web projects\"; without "
                    "a folder: same scope (resume after a budget pause)")
    sp.add_argument("folders", nargs="*", metavar="folders",
                    help="paths from the root of My Drive, or \"root\" (the root itself)")
    sp.add_argument("--never", nargs="+", action="extend", default=[], metavar="FOLDER",
                    help="folders never to read")
    sp.add_argument("--budget", type=float, help="cap in $ (5 by default)")
    cmd("bank-refine", commands.bank_refine, "completes the bank categorization without redoing what is categorized")
    cmd("bank-reclassify", commands.bank_reclassify, "redoes ALL the bank categorization (paid, ~2-3 $): "
                                                     "prefer bank-refine")
    sp = cmd("facts-import", commands.facts_import, "initial pass of learned facts (done by the service)")
    sp.add_argument("--estimate", action="store_true",
                    help="estimated size and cost only (free)")
    sp.add_argument("--budget", type=float, help="cap in $ (4 by default)")
    for ext in extensions.loaded():  # extensions' subcommands (extensions.py)
        if ext.cli:
            ext.cli(sub, cmd)
    return p


def parse(argv: list[str]) -> argparse.Namespace:
    """Command-line arguments; without a command: run."""
    p = parser()
    args, extra = p.parse_known_args(argv or ["run"])
    if extra:
        if args.cmd != "drive-import" or any(a.startswith("-") for a in extra):
            p.error(f"unrecognized arguments: {' '.join(extra)}")
        args.folders += extra  # folders after an option ("--budget 5 Flat")
    if args.cmd is None:  # only general options
        args = p.parse_args(["run"])
    return args


def main(argv: list[str] | None = None) -> None:
    """Every command except `health` (handled by __main__, loading nothing but the settings)."""
    args = parse(sys.argv[1:] if argv is None else argv)
    channels.install(NOTIFIER)  # the features' notifications: Telegram (only channel)
    args.func(args)
