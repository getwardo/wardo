"""Weather connector (Open-Meteo, no key; code: client.py). No periodic task: read by the reminders."""
from ..base import Connector

CONNECTOR = Connector(name="weather", configured=lambda: True)
