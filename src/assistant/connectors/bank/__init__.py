"""Bank connector (Enable Banking, read only; code: client.py, categorization: categorize.py)."""
from ... import db
from ...settings import settings
from ..base import Connector, Job, Status, failure
from . import client


def _status():
    if not client.configured():
        yield Status("bank", "not configured (ENABLEBANKING_APP_ID or key missing)")
        return
    try:
        app = client._api("GET", "/application")
        with db.conn() as c:
            sess = client._session(c)
        yield Status("bank", f"ok (application {app.get('name')}, active={app.get('active')}, "
                             f"{'consent active' if sess else 'no consent: /bank connect'})")
    except Exception as e:
        yield failure("bank", e)


CONNECTOR = Connector(name="bank", configured=client.configured, status=_status,
                      jobs=lambda: (Job("bank", client.tick, order=40, hours=tuple(settings.BANK_HOURS)),))
