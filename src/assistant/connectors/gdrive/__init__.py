"""Google Drive connector (code: client.py; authorization shared with the calendar: connectors/google/oauth.py)."""
from ...i18n import t
from ..base import Connector, Job, Status
from ..google import oauth
from . import client


def _status():
    if oauth.connected():  # without a connected calendar, no line (same token)
        yield Status("google drive", t("authorized (read only)") if oauth.has_scope(oauth.SCOPE_DRIVE)
                     else t("not authorized yet (run /google again)"))


CONNECTOR = Connector(
    name="gdrive", configured=lambda: oauth.connected() and oauth.has_scope(oauth.SCOPE_DRIVE), status=_status,
    jobs=lambda: (Job("google drive", client.sync, order=30),))
