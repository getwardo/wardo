"""Transcription of voice messages (OpenAI API). The audio is not kept: only the text goes to chat_log."""
import logging

import httpx

from ... import clock, db
from ...settings import settings

log = logging.getLogger(__name__)
_URL = "https://api.openai.com/v1/audio/transcriptions"
_http = httpx.Client(timeout=120)
MAX_SECONDS = 600  # beyond, refused (cost, and it is no longer a question)


class STTError(Exception):
    pass


def configured() -> bool:
    return bool(settings.OPENAI_API_KEY)


def transcribe(audio: bytes, filename: str, seconds: float) -> str:
    r = _http.post(
        _URL, headers={"Authorization": f"Bearer {settings.OPENAI_API_KEY}"},
        data={"model": settings.STT_MODEL, "language": settings.LANGUAGE, "response_format": "json"},
        files={"file": (filename, audio)},
    )
    if r.status_code != 200:
        try:
            msg = r.json().get("error", {}).get("message", "")
        except Exception:
            msg = r.text[:200]
        raise STTError(f"transcription refused ({r.status_code}): {msg[:300]}")
    text = (r.json().get("text") or "").strip()
    _log_usage(seconds)
    return text


def _log_usage(seconds: float):
    # same table as the Claude calls: model = "stt:<model>", input_tokens = seconds of audio
    try:
        with db.conn() as c:
            db.usage.add_audio_seconds(c, day=clock.home_today(), model=f"stt:{settings.STT_MODEL}", seconds=max(1, round(seconds)))
    except Exception:
        log.exception("stt usage counting")
