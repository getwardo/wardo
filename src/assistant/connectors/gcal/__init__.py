"""Google Calendar connector (code: client.py)."""
from ...i18n import t
from ..base import Connector, Job, Status, failure
from ..google import oauth
from . import client


def _status():
    if not oauth.connected():
        yield Status("google calendar", t("not connected") + ("" if oauth.configured() else t(" (no GOOGLE_CLIENT_ID)")))
        return
    try:
        yield Status("google calendar", t("ok ({detail})", detail=client.check()))
    except Exception as e:
        yield failure("google calendar", e)


CONNECTOR = Connector(
    name="gcal", configured=oauth.connected, status=_status,
    jobs=lambda: (Job("google calendar", client.sync, order=20),))
