"""Transcription connector for voice messages (OpenAI API; code: client.py). No periodic task."""
from ...settings import settings
from ..base import Connector

CONNECTOR = Connector(name="stt", configured=lambda: bool(settings.OPENAI_API_KEY))
