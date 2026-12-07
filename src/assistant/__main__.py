"""Entry point: python -m assistant <command> (list: python -m assistant -h, cli/__init__.py).

`health` (Docker healthcheck, every 60 s) only loads the settings: not the model, nor the API clients.
"""
import os
import sys
import time

from .settings import settings


def main():
    os.umask(0o077)  # created files (attachment copies, tokens...) readable by the assistant only
    cmd = sys.argv[1] if len(sys.argv) > 1 else "run"
    if cmd == "health":
        try:
            age = time.time() - os.path.getmtime(settings.HEARTBEAT)
        except OSError:
            sys.exit(1)
        sys.exit(0 if age < settings.POLL_SECONDS * 3 else 1)
    from . import cli  # loads everything else (heavy dependencies): only for the real commands

    cli.main(sys.argv[1:])


if __name__ == "__main__":
    main()
