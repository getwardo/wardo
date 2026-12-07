"""Table `llm_usage`: consumption per day, model and usage (Claude calls, voice, transcription, web searches,
external APIs billed per request: input_tokens = number of requests or seconds of audio).

Costs are computed outside the database (prices in llm); the sums, in SQL.
"""
from datetime import date


def add_call(c, *, day: date, model: str, purpose: str, i: int, o: int, cw: int, cr: int) -> None:
    """One Anthropic SDK call (input and output tokens, cache written and read)."""
    c.execute(
        """INSERT INTO llm_usage(day, model, purpose, calls, input_tokens, output_tokens, cache_write_tokens,
                                 cache_read_tokens)
           VALUES (%s, %s, %s, 1, %s, %s, %s, %s)
           ON CONFLICT (day, model, purpose) DO UPDATE SET calls = llm_usage.calls + 1,
             input_tokens = llm_usage.input_tokens + excluded.input_tokens,
             output_tokens = llm_usage.output_tokens + excluded.output_tokens,
             cache_write_tokens = llm_usage.cache_write_tokens + excluded.cache_write_tokens,
             cache_read_tokens = llm_usage.cache_read_tokens + excluded.cache_read_tokens""",
        (day, model, purpose, i, o, cw, cr),
    )


def add_tokens(c, *, day: date, model: str, purpose: str, calls: int, i: int, o: int, cr: int) -> None:
    """Usage outside the Anthropic SDK (real-time voice...)."""
    c.execute(
        """INSERT INTO llm_usage(day, model, purpose, calls, input_tokens, output_tokens, cache_read_tokens)
           VALUES (%s, %s, %s, %s, %s, %s, %s)
           ON CONFLICT (day, model, purpose) DO UPDATE SET calls = llm_usage.calls + excluded.calls,
             input_tokens = llm_usage.input_tokens + excluded.input_tokens,
             output_tokens = llm_usage.output_tokens + excluded.output_tokens,
             cache_read_tokens = llm_usage.cache_read_tokens + excluded.cache_read_tokens""",
        (day, model, purpose, calls, i, o, cr),
    )


def add_count(c, *, day: date, model: str, purpose: str, n: int) -> None:
    """Requests billed per unit: calls = input_tokens = n."""
    c.execute(
        """INSERT INTO llm_usage(day, model, purpose, calls, input_tokens, output_tokens)
           VALUES (%s, %s, %s, %s, %s, 0)
           ON CONFLICT (day, model, purpose) DO UPDATE SET calls = llm_usage.calls + excluded.calls,
             input_tokens = llm_usage.input_tokens + excluded.input_tokens""",
        (day, model, purpose, n, n))


def add_audio_seconds(c, *, day: date, model: str, seconds: int) -> None:
    """One transcribed voice message (purpose 'voice_message'): input_tokens = seconds of audio."""
    c.execute(
        """INSERT INTO llm_usage(day, model, purpose, calls, input_tokens, output_tokens)
           VALUES (%s, %s, 'voice_message', 1, %s, 0)
           ON CONFLICT (day, model, purpose) DO UPDATE SET calls = llm_usage.calls + 1,
             input_tokens = llm_usage.input_tokens + excluded.input_tokens""",
        (day, model, seconds),
    )


def totals_by_model(c) -> list[dict]:
    """Since the beginning, per model: i, o, cw, cr (cumulative cost: caps of the archive and the Drive)."""
    return c.execute(
        "SELECT model, sum(input_tokens) AS i, sum(output_tokens) AS o, sum(cache_write_tokens) AS cw, "
        "sum(cache_read_tokens) AS cr FROM llm_usage GROUP BY model").fetchall()


def totals_by_model_for(c, purpose: str) -> list[dict]:
    """Since the beginning, per model, for one usage (e.g. 'facts')."""
    return c.execute(
        """SELECT model, sum(input_tokens) i, sum(output_tokens) o, sum(cache_write_tokens) cw, sum(cache_read_tokens) cr
           FROM llm_usage WHERE purpose = %s GROUP BY model""", (purpose,)).fetchall()


def month_by_model(c) -> list[dict]:
    """Current month, per model (/cost): calls, i, o, cw, cr."""
    return c.execute(
        """SELECT model, sum(calls) calls, sum(input_tokens) i, sum(output_tokens) o, sum(cache_write_tokens) cw,
                  sum(cache_read_tokens) cr FROM llm_usage
           WHERE day >= date_trunc('month', now())::date GROUP BY model ORDER BY model""").fetchall()


def day_by_model(c, day: date) -> list[dict]:
    """One day, per model (daily budget): calls, i, o, cw, cr."""
    return c.execute(
        "SELECT model, sum(calls) AS calls, sum(input_tokens) AS i, sum(output_tokens) AS o, "
        "sum(cache_write_tokens) AS cw, sum(cache_read_tokens) AS cr FROM llm_usage WHERE day = %s GROUP BY model",
        (day,)).fetchall()


def month_calls(c, model: str) -> int:
    """Calls of the current month for a model (e.g. 'api:flightaware', quota)."""
    r = c.execute("SELECT coalesce(sum(calls), 0) n FROM llm_usage WHERE model=%s "
                  "AND day >= date_trunc('month', now())::date", (model,)).fetchone()
    return int(r["n"])


def document_costs(c, model: str) -> dict[str, dict]:
    """Per usage ('document', 'transcription') for a model: calls, i, o, cw, cr (Drive estimate)."""
    return {r["purpose"]: r for r in c.execute(
        """SELECT purpose, sum(calls) AS calls, sum(input_tokens) AS i, sum(output_tokens) AS o,
                  sum(cache_write_tokens) AS cw, sum(cache_read_tokens) AS cr FROM llm_usage
           WHERE model = %s AND purpose IN ('document', 'transcription') GROUP BY purpose""",
        (model,)).fetchall()}
