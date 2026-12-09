"""Return relay of the authorizations (relay/ in the repository, https://getwardo.com/oauth by default).

Google and the bank send the browser back to a fixed public address; the relay keeps that return for 15 minutes and
this module fetches it with the state it created (only it knows the state), then hands it to the connector that
finishes the connection. Without a relay (OAUTH_RELAY empty), the return address is pasted into Telegram as before.
What goes through the relay (a code, a state) is useless without the secrets kept here.
"""
import logging
import threading
import time
from collections.abc import Callable

import httpx

from ..settings import settings

log = logging.getLogger(__name__)
_http = httpx.Client(timeout=20)
WAIT_SECONDS = 1800  # as long as the pending authorization (30 min)
EVERY = 4.0


def base() -> str:
    return settings.OAUTH_RELAY.rstrip("/")


def address(kind: str) -> str:
    """Public return address of a kind of authorization ("google", "bank"), "" without a relay."""
    return f"{base()}/{kind}" if base() else ""


def handles(redirect: str) -> bool:
    """This return address goes through the relay (it is then fetched, nobody has to paste it)."""
    return bool(base()) and redirect.startswith(base() + "/")


def reachable() -> bool:
    if not base():
        return False
    try:
        r = _http.get(f"{base()}/health")
        return r.status_code == 200 and r.text.strip() == "ok"
    except httpx.HTTPError:
        return False


def fetch(state: str) -> str | None:
    """The query of the return (once: the relay deletes it), None while nothing came back."""
    r = _http.get(f"{base()}/poll", params={"state": state})
    if r.status_code == 204:
        return None
    r.raise_for_status()
    return r.text


def wait(state: str, redirect: str, still_pending: Callable[[str], bool], on_return: Callable[[str], None],
         seconds: float = WAIT_SECONDS, every: float = EVERY) -> threading.Thread:
    """Fetches the return of `state` in the background (thread), then calls on_return("<redirect>?<query>"), the same
    text as a return address pasted into Telegram. Stops when the authorization is no longer pending (finished by a
    pasted address, replaced by a new link, or expired)."""

    def run():
        end = time.monotonic() + seconds
        while time.monotonic() < end and still_pending(state):
            try:
                query = fetch(state)
            except Exception as e:  # relay or network down: the pasted address still works
                log.warning("oauth relay: %s", e)
                query = None
            if query is not None:
                if still_pending(state):
                    on_return(f"{redirect}?{query}")
                return
            time.sleep(every)

    th = threading.Thread(target=run, daemon=True, name="oauth-relay")
    th.start()
    return th
