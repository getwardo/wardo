"""Parcels connector (17TRACK; code: client.py). The periodic check is a task of features/travel.py
(thrifty mode: it decides which numbers deserve a 17TRACK credit, based on the follow-ups)."""
from ...i18n import t
from ..base import Connector, Status, failure
from . import client


def _status():
    if not client.configured():
        yield Status(t("parcels (17TRACK)"), t("not configured (TRACK17_API_KEY)"))
        return
    try:
        q = client._api("/getquota", {}, "check")
        yield Status(t("parcels (17TRACK)"), f"ok ({q})")
    except Exception as e:
        yield failure(t("parcels (17TRACK)"), e)


CONNECTOR = Connector(name="parcels", configured=client.configured, status=_status)
