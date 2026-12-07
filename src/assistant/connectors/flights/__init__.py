"""Flights connector (FlightAware AeroAPI; code: client.py)."""
from ...i18n import t
from ..base import Connector, Job, Status
from . import client


def _status():
    yield Status(t("flights (FlightAware)"),
                 t("key present") if client.configured() else t("not configured (FLIGHTAWARE_API_KEY)"))


CONNECTOR = Connector(name="flights", configured=client.configured, status=_status,
                      jobs=lambda: (Job("flights", client.poll, order=70),))
