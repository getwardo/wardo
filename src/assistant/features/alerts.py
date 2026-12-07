"""Connector events -> the feature that decides on the message (connectors.base.Alert: source, kind, data)."""
from ..connectors.base import Alert
from . import agenda, banking, drive, review, travel


def handle(a: Alert) -> None:
    if a.source == "gcal":
        agenda.on_alert(a)
    elif a.source == "gdrive":
        drive.on_alert(a)
    elif a.source == "bank":
        if a.kind == "month":
            review.monthly(a.data["start"])
        else:
            banking.on_alert(a)
    elif a.source == "flights":
        travel.on_flight_alert(a)
    else:
        raise ValueError(f"event with no recipient: {a.source}/{a.kind}")
