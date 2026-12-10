"""The assistant's settings, read once from the environment (typed object, pydantic).

Nothing is read or checked at import: `get_settings()` builds the object at first use (then keeps it), and
`require()` checks the required variables at the start of the commands that need them (`run`, `check`...).
`settings` is a lazy shortcut: `settings.TZ` == `get_settings().TZ`.
"""
import os
import re
from functools import cache
from typing import Any, ClassVar, cast
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# Variables without which the assistant does not start (order of the error message).
# TELEGRAM_CHAT_ID is optional: without it, the owner pairs with a link (channels/telegram/owner.py).
REQUIRED = ("GMAIL_USER", "GMAIL_APP_PASSWORD", "TELEGRAM_BOT_TOKEN", "ANTHROPIC_API_KEY",
            "ASSISTANT_DB_PASSWORD", "OWNER_NAME")

# settings whose surrounding spaces are removed (copy-paste of a secret)
_STRIPPED = ("GMAIL_USER", "GMAIL_APP_PASSWORD", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "ANTHROPIC_API_KEY",
             "ASSISTANT_DB_PASSWORD", "OPENAI_API_KEY", "GEMINI_API_KEY", "VOICE_TOKEN", "ASK_TOKEN", "ASK_TAILSCALE_USER",
             "FLIGHTAWARE_API_KEY", "TRACK17_API_KEY", "ENABLEBANKING_APP_ID", "GOOGLE_CLIENT_ID",
             "GOOGLE_CLIENT_SECRET")


class Settings(BaseModel):
    """Upper-case fields = names of the environment variables (alias when the name differs)."""

    model_config = ConfigDict(extra="ignore", arbitrary_types_allowed=True)

    # --- required (checked by require()) ---
    GMAIL_USER: str = ""
    GMAIL_APP_PASSWORD: str = Field("", repr=False)
    TELEGRAM_BOT_TOKEN: str = Field("", repr=False)
    TELEGRAM_CHAT_ID: int = 0  # optional: 0 = the chat paired with a code (channels/telegram/owner.py)
    TELEGRAM_PAIR_CODE: str = Field("", repr=False)  # pairing code written by `wardo setup` (otherwise kept in the db)
    ANTHROPIC_API_KEY: str = Field("", repr=False)  # read directly by the SDK; only its presence is checked here
    ASSISTANT_DB_PASSWORD: str = Field("", repr=False)

    # --- instance: what is specific to the user (no personal value by default) ---
    OWNER_NAME: str = ""  # the user's name, in the models' instructions (required: see REQUIRED)
    ASSISTANT_NAME: str = "Wardo"  # the assistant's name, said by the voice and shown in some messages
    TZ: ZoneInfo = ZoneInfo("UTC")  # home time zone
    HOME_CITY: str = ""  # home: default location (clock, where)
    HOME_COUNTRY: str = ""  # home country (return messages, default location)
    # Postgres full-text search configuration (language of the emails). WARNING: the generated `tsv` columns
    # (chunks, gcal_events) and the messages_fts index are built with it by the migrations (0001 in `french`, 0010
    # rebuilds them for another configuration); changing it later needs a new migration that rebuilds them
    # (otherwise the queries find nothing any more or no longer use the index).
    TEXT_SEARCH_CONFIG: str = "english"
    # extendedProperties.private key of the Google Calendar events created by the assistant (do not change on an
    # existing instance: its events would no longer be recognized)
    GCAL_MARK: str = "assistant"
    ENV_FILE: str = ".env"  # where the secrets live (quoted in the help messages)
    DB_HOST: str = Field("postgres", alias="ASSISTANT_DB_HOST")
    DB_NAME: str = Field("assistant", alias="ASSISTANT_DB_NAME")
    DB_USER: str = Field("assistant", alias="ASSISTANT_DB_USER")
    # The user's language: fixed messages (i18n/) and the models' answers ("en" or "fr")
    LANGUAGE: str = "en"
    # Loaded extensions (Python packages, comma-separated; see extensions.py)
    EXTENSIONS: list[str] = Field(default_factory=list, alias="ASSISTANT_EXTENSIONS")

    # History loaded on its own at the first start, in days (emails, then learned facts; the calendar is read over the
    # same span): useful from day one. 0 = nothing (the history can still be loaded later: `wardo archive`).
    HISTORY_DAYS: int = 730

    POLL_SECONDS: int = 300
    REVIEW_HOUR: int = 8
    MODEL_TRIAGE: str = "claude-haiku-5-5"
    MODEL_WRITE: str = "claude-sonnet-5-5"

    # Spending circuit breaker: beyond it, background work (sorting, indexing, bank, reminders) waits for the next
    # day. Conversation, drafts and the morning review are never blocked. Adjustable on Telegram: /budget <amount>.
    LLM_DAILY_BUDGET: float = 5.0

    # Voice: transcription of Telegram voice messages (OpenAI API; without a key, voice messages are just refused).
    OPENAI_API_KEY: str = Field("", repr=False)
    GEMINI_API_KEY: str = Field("", repr=False)  # live voice with a Gemini Live model (VOICE_MODEL=gemini-...)
    STT_MODEL: str = "gpt-transcribe"
    STT_PRICE_PER_MIN: float = 0.006  # $/minute of audio, for /cost (to be checked)

    # Live voice: continuous voice conversation (/voice page, OpenAI Realtime voice-to-voice model that delegates to
    # Claude). Without a token, /voice refuses everything. Cap of minutes per day (30 min by default).
    VOICE_TOKEN: str = Field("", alias="ASSISTANT_VOICE_TOKEN", repr=False)
    # live voice model; empty: gemini-4-live with a Gemini key, otherwise gpt-realtime-2.1-mini (_voice_model)
    VOICE_MODEL: str = ""
    VOICE_GENDER: str = "female"  # female | male: voice of the calls (features/profile; /voice buttons win)
    VOICE_VOICE: str = ""  # exact OpenAI voice (empty: by VOICE_GENDER, marin / cedar)
    GEMINI_VOICE: str = ""  # exact Gemini Live voice (empty: by VOICE_GENDER, sulafat / achird)
    VOICE_TRANSCRIBE: str = "gpt-4o-mini-transcribe"  # subtitles and Telegram copy
    VOICE_DAY_MINUTES: int = 30
    VOICE_SESSION_MINUTES: int = 15
    VOICE_IDLE_SECONDS: int = 60  # silence: the voice assistant hangs up
    VOICE_SESSIONS_PER_HOUR: int = 10
    VOICE_ASKS_PER_SESSION: int = 40
    VOICE_URL: str = ""  # address of the voice page for /voice (https://<server>:8443/voice, tailnet only)

    # HTTP entry point /ask (Siri Shortcut), published on 127.0.0.1 and exposed to the tailnet only by tailscale serve.
    # Without a token, /ask refuses everything (the server starts anyway if the bank is configured: /bank/callback).
    ASK_TOKEN: str = Field("", alias="ASSISTANT_ASK_TOKEN", repr=False)
    ASK_PORT: int = 8766
    ASK_PER_HOUR: int = 30
    # if set: only this Tailscale identity (Tailscale-User-Login header set by tailscale serve) is accepted
    ASK_TAILSCALE_USER: str = ""

    # Proactive reminders: night silence (nothing automatic rings; a reminder falling at night goes at its end),
    # eve of a departure, delay before an appointment, cap of automatic reminders per day.
    QUIET_START: str = "22:30"
    QUIET_END: str = "07:30"
    DEPART_EVE_HOUR: int = 18
    RDV_BEFORE_MIN: int = 120
    REMINDERS_PER_DAY: int = 6

    # Web search in conversation (Anthropic's web tool, ~1 ct per search + pages read): Haiku up to
    # WEB_CHAT_MAX searches per exchange; "🔎 Dig deeper" button: Sonnet up to WEB_DEEP_MAX.
    WEB_CHAT_MAX: int = 5
    WEB_DEEP_MAX: int = 10
    # $: beyond it, Sonnet answers with what it has (checked between two calls: may overshoot by one call, ~15 ct)
    DEEP_MAX_COST: float = 0.4

    # Flight status: FlightAware AeroAPI (Personal plan; without a key, disabled). Monthly cap of requests.
    FLIGHTAWARE_API_KEY: str = Field("", repr=False)
    FLIGHT_MONTHLY_CALLS: int = 800
    FLIGHT_DELAY_MIN: int = 20  # delay reported from

    # Parcel tracking: 17TRACK API (free plan; without a key, disabled). Monthly cap of registered numbers.
    TRACK17_API_KEY: str = Field("", repr=False)
    # 17TRACK free credit: 200 numbers in total (free plan) -> ~10 months at 20/month
    PARCEL_MONTHLY_REGISTER: int = 20
    PARCEL_EVERY_HOURS: float = 3.0
    PARCEL_MAX_DAYS: int = 45
    PARCEL_QUIET_DAYS: int = 7  # thrifty mode: active tracking after N days without news

    # Bank (Enable Banking, read-only; without an application id or without a key: disabled)
    ENABLEBANKING_APP_ID: str = ""
    ENABLEBANKING_KEY_FILE: str = "/data/enablebanking.pem"
    ENABLEBANKING_API: str = "https://api.enablebanking.com"
    BANK_ASPSP: str = ""  # name of the bank at Enable Banking (e.g. "Revolut")
    BANK_COUNTRY: str = ""  # country code of the bank (e.g. FR)
    BANK_REDIRECT: str = ""  # return address of the consent (https://<server>/bank/callback)
    BANK_HOURS: list[int] = [7, 12, 17, 22]  # hours of the statements (PSD2 quotas ~4/day without the user)
    BANK_WEB_BUDGET: int = 150  # counterparties searched on the web per statement, at most

    # Google Calendar / Drive (OAuth; without a client: disabled)
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = Field("", repr=False)
    GOOGLE_TOKEN_FILE: str = "/data/google_token.json"
    # Google client sent as a JSON file on Telegram (used when GOOGLE_CLIENT_ID is empty), and the return address of a
    # "web application" client given in .env (empty: the relay for a web client, 127.0.0.1 for a desktop client)
    GOOGLE_CLIENT_FILE: str = "/data/google_client.json"
    GOOGLE_REDIRECT: str = ""
    # Return relay of the authorizations (relay/ in the repository): Google and the bank come back to it, the
    # assistant fetches the return. Empty: return addresses pasted into Telegram, bank return on BANK_REDIRECT.
    OAUTH_RELAY: str = "https://getwardo.com/oauth"

    # Document memory: copies of attachments, threads of the embedding model
    FILES_DIR: str = "/data/files"
    EMBED_THREADS: int = 4

    # --- constants (not environment variables) ---
    # Prices $/million tokens (input, output), for the /cost command.
    PRICES: ClassVar[dict[str, tuple[float, float]]] = {
        "claude-haiku-5-5": (0.10, 0.50), "claude-sonnet-5-5": (2.00, 10.00), "claude-opus-5-5": (4.00, 20.00)}
    # $/million tokens (input, cached input, output), OpenAI price list read on 2026-11-12.
    # llm_usage.model = 'rt:<model>:<audio|text>'; input_tokens uncached, cache_read_tokens = cached.
    RT_PRICES: ClassVar[dict[str, dict[str, tuple[float, float, float]]]] = {
        "gpt-realtime-2.1-mini": {"audio": (10.0, 0.30, 20.0), "text": (0.60, 0.06, 2.40)},
        "gpt-realtime-mini": {"audio": (10.0, 0.30, 20.0), "text": (0.60, 0.06, 2.40)},
        "gpt-realtime-2.1": {"audio": (32.0, 0.40, 64.0), "text": (4.0, 0.40, 24.0)},
        "gpt-realtime-2": {"audio": (32.0, 0.40, 64.0), "text": (4.0, 0.40, 24.0)},
        "gpt-4o-mini-transcribe": {"audio": (1.25, 1.25, 5.0), "text": (1.25, 1.25, 5.0)},
        # Gemini Live (grid of 2026-12-09; cache price not published for Live: counted at the full price)
        "gemini-4-live": {"audio": (3.0, 3.0, 12.0), "text": (0.75, 0.75, 4.50)},
    }
    # transcription billed by length (depending on the model): $/minute
    STT_PRICES: ClassVar[dict[str, float]] = {"gpt-4o-mini-transcribe": 0.003}
    WEB_SEARCH_PRICE: ClassVar[float] = 0.01  # $ per search (10 $ / 1,000)
    # Price per request of the external APIs ($), for /cost and the circuit breaker (llm_usage.model = 'api:<name>',
    # input_tokens = requests)
    API_PRICES: ClassVar[dict[str, float]] = {"api:flightaware": 0.005, "api:17track": 0.0}
    HEARTBEAT: ClassVar[str] = "/tmp/heartbeat"

    @field_validator(*_STRIPPED, mode="before")
    @classmethod
    def _strip(cls, v: Any) -> Any:
        return v.strip() if isinstance(v, str) else v

    @field_validator("TELEGRAM_CHAT_ID", mode="before")
    @classmethod
    def _chat_id(cls, v: Any) -> Any:
        return 0 if isinstance(v, str) and not v.strip() else v  # missing: pairing (owner.py)

    @field_validator("GMAIL_USER", "ASK_TAILSCALE_USER")
    @classmethod
    def _lower(cls, v: str) -> str:
        return v.lower()

    @field_validator("GMAIL_APP_PASSWORD")
    @classmethod
    def _no_spaces(cls, v: str) -> str:
        return v.replace(" ", "")  # Google shows it in groups of 4

    @field_validator("TZ", mode="before")
    @classmethod
    def _tz(cls, v: Any) -> Any:
        return ZoneInfo(v) if isinstance(v, str) else v

    @field_validator("TEXT_SEARCH_CONFIG")
    @classmethod
    def _regconfig(cls, v: str) -> str:
        # inserted as is in the SQL (as a constant, so that the expression index is used): simple name only
        if not re.fullmatch(r"[a-z_][a-z0-9_]*", v):
            raise ValueError(f"invalid TEXT_SEARCH_CONFIG: {v!r}")
        return v

    @field_validator("ENABLEBANKING_API")
    @classmethod
    def _no_trailing_slash(cls, v: str) -> str:
        return v.rstrip("/")

    @field_validator("BANK_HOURS", mode="before")
    @classmethod
    def _hours(cls, v: Any) -> Any:
        return [int(h) for h in v.split(",")] if isinstance(v, str) else v

    @field_validator("LANGUAGE", mode="before")
    @classmethod
    def _lang(cls, v: Any) -> Any:
        return v.strip().lower() if isinstance(v, str) else v

    @field_validator("EXTENSIONS", mode="before")
    @classmethod
    def _names(cls, v: Any) -> Any:
        return [n.strip() for n in v.split(",") if n.strip()] if isinstance(v, str) else v

    @model_validator(mode="after")
    def _voice_model(self) -> Settings:
        if not self.VOICE_MODEL:
            self.VOICE_MODEL = "gemini-4-live" if self.GEMINI_API_KEY or not self.OPENAI_API_KEY else "gpt-realtime-2.1-mini"
        return self

    @property
    def VOICE_PROVIDER(self) -> str:
        """Live voice provider, from the model: "gemini" (Gemini Live, WebSocket) or "openai" (Realtime, WebRTC)."""
        return "gemini" if self.VOICE_MODEL.startswith("gemini") else "openai"

    @property
    def VOICE_API_KEY(self) -> str:
        return self.GEMINI_API_KEY if self.VOICE_PROVIDER == "gemini" else self.OPENAI_API_KEY

    @property
    def DATABASE_URL(self) -> str:  # same form as the other settings
        return (f"host={self.DB_HOST} port=5432 dbname={self.DB_NAME} user={self.DB_USER} "
                f"password={self.ASSISTANT_DB_PASSWORD}")

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> Settings:
        return cls.model_validate(dict(os.environ if env is None else env))


@cache
def get_settings() -> Settings:
    """Settings read once from the environment (at first use)."""
    return Settings.from_env()


def reset_settings() -> None:
    """Reads the environment again at the next use (tests)."""
    get_settings.cache_clear()


def require(*names: str) -> None:
    """Stops the program if a required variable is missing (by default: all those of REQUIRED)."""
    s = get_settings()
    for name in names or REQUIRED:
        field = next((k for k, f in Settings.model_fields.items() if name in (k, f.alias)), name)
        if not getattr(s, field, None):
            raise SystemExit(f"Missing variable: {name}")


class _LazySettings:
    """Shortcut to get_settings(): read at the first attribute requested, not at import."""

    def __getattr__(self, name: str) -> Any:
        return getattr(get_settings(), name)

    def __setattr__(self, name: str, value: Any) -> None:
        raise AttributeError("read-only shortcut: change get_settings() (tests: `cfg` fixture)")


settings = cast(Settings, _LazySettings())
