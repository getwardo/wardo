"""Command line (argparse): commands and options; light healthcheck."""
import os
import subprocess
import sys

import pytest

from assistant import cli
from assistant.cli import commands


def test_commands_and_options():
    p = cli.parse
    a = p(["drive-import", "root", "Papers/Taxes", "Home", "--never", "Accounting", "Personal",
           "WEB Projects", "--budget", "5"])
    assert (a.func, a.folders, a.never, a.budget) == (commands.drive_import, ["root", "Papers/Taxes",
                                                      "Home"], ["Accounting", "Personal", "WEB Projects"], 5.0)
    a = p(["drive-import", "--budget", "7"])
    assert (a.folders, a.never, a.budget) == ([], [], 7.0)
    a = p(["drive-import", "root", "--budget", "5", "Home"])  # folder after an option: accepted
    assert a.folders == ["root", "Home"] and a.budget == 5.0
    a = p(["facts-import", "--estimate", "--budget", "4"])
    assert (a.func, a.estimate, a.budget) == (commands.facts_import, True, 4.0)
    assert p(["archive", "730"]).days == 730 and p(["archive"]).days == 730
    assert p(["backfill", "60"]).days == 60 and p(["backfill"]).days == 60
    assert p(["migrate", "--status"]).status and not p(["migrate"]).status
    for name, fn in (("run", commands.run), ("health", commands.health), ("check", commands.check),
                     ("review", commands.review), ("bank-refine", commands.bank_refine),
                     ("bank-reclassify", commands.bank_reclassify), ("drive-inventory", commands.drive_inventory)):
        assert p([name]).func is fn
    assert p([]).func is commands.run


def test_unknown_command():
    for argv in (["unknown"], ["archive", "--force"], ["eval", "--intruder"]):
        with pytest.raises(SystemExit) as e:
            cli.parse(argv)
        assert e.value.code not in (0, None)


def test_light_healthcheck(tmp_path):
    """`health` (every 60 s) loads neither the command line, nor the model, nor the API clients."""
    code = ("import sys; sys.argv = ['assistant', 'health']\n"
            "from assistant import __main__ as m\n"
            "try:\n    m.main()\nexcept SystemExit as e:\n    code = e.code\n"
            "heavy = [n for n in ('assistant.cli', 'assistant.llm', 'anthropic', 'fastapi', 'httpx', 'assistant.db')"
            " if n in sys.modules]\n"
            "print(code, heavy)")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path), "GMAIL_USER": "me@example.com",
           "TELEGRAM_CHAT_ID": "42"}
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=60)
    assert out.stdout.strip() in ("0 []", "1 []"), out.stdout + out.stderr
