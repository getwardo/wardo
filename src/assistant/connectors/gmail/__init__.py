"""Gmail connector (IMAP; code: client.py). Checking for new mails is a job of the triage feature
(features/triage.py: reading, sorting and reporting go together); the connector provides the session and parsing."""
from ...i18n import t
from ...settings import settings
from ..base import Connector, Status, failure
from . import client


def _status():
    try:
        with client.session() as g:
            _, uidnext = g.select_all()
            yield Status("gmail", t("ok (folders {folders}, ~{n} messages)", folders=g.folders, n=uidnext - 1))
    except Exception as e:
        yield failure("gmail", e)


CONNECTOR = Connector(name="gmail", configured=lambda: bool(settings.GMAIL_USER and settings.GMAIL_APP_PASSWORD),
                      status=_status)
