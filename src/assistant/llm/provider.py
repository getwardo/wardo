"""Model provider: the `Provider` interface and its Anthropic implementation (the only place that talks to the SDK).

A provider can do:
- `structured`: a call with structured output (imposed pydantic schema), instructions possibly cached;
- `tool_loop`: model + read tools (ours, plus server-side web search) until a structured answer, with caps on
  searches and cost;
- `read_document`: text of a document or an image (transcription);
- `web_research`: free web search then structured classification (two steps);
- `ping`: minimal call for `check`;
- `transient`: its transient failures (network, overload, exhausted credit...), consulted by costs.transient.

It checks the budget (costs.check_budget) before each call and counts each call (costs.log_call). The instructions
and schemas come from tasks.py: the provider only carries them. Another provider (OpenRouter, another key) will
implement the same interface.
"""
import base64
import logging
from collections.abc import Callable
from typing import Any, Protocol

import anthropic

from ..settings import settings
from . import costs
from .costs import LLMError, Usage

log = logging.getLogger("assistant.llm")
RunTool = Callable[[str, dict], tuple[str, bool]]  # read tool: (name, arguments) -> (result, error)
EPHEMERAL = {"type": "ephemeral"}

WEB_TOOLS = {  # Haiku: simple variants (the "_20260209" ones cost more tokens for the same result, measured)
    "haiku": ("web_search_20250305", "web_fetch_20250910"),
    "other": ("web_search_20260209", "web_fetch_20260209"),
}


class Provider(Protocol):
    def structured(self, *, model: str, effort: str, purpose: str, system: str | list[str], user: str, schema,
                   max_tokens: int, cache: bool = False) -> Any: ...

    def tool_loop(self, system: str | list[str], user: str, schema, purpose: str, tool_defs: list,
                  run_tool: RunTool, steps: int = 10, used: list | None = None, model: str | None = None,
                  web: int = 0, effort: str = "medium", stats: dict | None = None, messages: list | None = None,
                  max_cost: float | None = None, web_per_call: int | None = None) -> Any: ...

    def read_document(self, *, model: str, purpose: str, system: str, data: bytes, media_type: str,
                      instruction: str, max_tokens: int, effort: str) -> str: ...

    def web_research(self, *, model: str, purpose: str, system: str, ask: str, final: str, schema,
                     max_searches: int, attempts: int = 5) -> Any: ...

    def ping(self, model: str) -> tuple[str, int, int]: ...


def system_blocks(system: str | list[str]) -> list[dict]:
    """Instructions in blocks, cache point on the last one: everything before it (tools, instructions, facts) is read
    again at 0.1x for 5 min if not a byte has changed. The variable part (date, context, question) comes after."""
    parts = [system] if isinstance(system, str) else list(system)
    blocks = [{"type": "text", "text": p} for p in parts if p]
    blocks[-1]["cache_control"] = EPHEMERAL  # type: ignore[assignment]
    return blocks


def web_tools(model: str, searches: int) -> list[dict]:
    ws, wf = WEB_TOOLS["haiku" if "haiku" in model else "other"]
    return [{"type": ws, "name": "web_search", "max_uses": searches},
            {"type": wf, "name": "web_fetch", "max_uses": max(2, searches), "max_content_tokens": 20000}]


def usage_of(r) -> Usage:
    """Usage of an SDK response (tokens, cache, server tools)."""
    u = r.usage
    stu = getattr(u, "server_tool_use", None)
    return Usage(input=u.input_tokens, output=u.output_tokens,
                 cache_write=getattr(u, "cache_creation_input_tokens", 0) or 0,
                 cache_read=getattr(u, "cache_read_input_tokens", 0) or 0,
                 web_searches=(getattr(stu, "web_search_requests", 0) or 0) if stu else 0,
                 web_fetches=(getattr(stu, "web_fetch_requests", 0) or 0) if stu else 0)


def anthropic_transient(e: BaseException) -> bool | None:
    """Transient failures of the Anthropic API (None: error that does not come from the SDK)."""
    if isinstance(e, (anthropic.APIConnectionError, anthropic.RateLimitError, anthropic.InternalServerError,
                      anthropic.AuthenticationError, anthropic.PermissionDeniedError)):
        return True
    if isinstance(e, anthropic.APIStatusError):
        if getattr(e, "type", None) in ("billing_error", "overloaded_error", "rate_limit_error", "api_error"):
            return True  # exhausted credit, overload...: wait, without limit, for it to come back
        msg = str(e).lower()
        return e.status_code >= 500 or e.status_code in (402, 408, 409, 429) or "credit" in msg or "billing" in msg
    return None


class AnthropicProvider:
    def __init__(self, client: Any = None):
        self.client: Any = client if client is not None else anthropic.Anthropic(max_retries=4)

    def _log(self, model: str, purpose: str, r) -> Usage:
        u = usage_of(r)
        costs.log_call(model, purpose, u)
        return u

    def structured(self, *, model, effort, purpose, system, user, schema, max_tokens, cache=False):
        """cache=True: instructions cached (close calls with the same instructions, e.g. successive batches)."""
        costs.check_budget(purpose)
        r = self.client.messages.parse(
            model=model,
            max_tokens=max_tokens,
            system=system_blocks(system) if cache else system,
            messages=[{"role": "user", "content": user}],
            output_config={"effort": effort},
            output_format=schema,
        )
        self._log(model, purpose, r)
        if r.stop_reason == "refusal":
            raise LLMError(f"{model} refused the request ({purpose})")
        if r.stop_reason == "max_tokens" or r.parsed_output is None:
            raise LLMError(f"Incomplete answer from {model} ({purpose}, stop={r.stop_reason})")
        return r.parsed_output

    def read_document(self, *, model, purpose, system, data, media_type, instruction, max_tokens, effort):
        costs.check_budget(purpose)
        block = {"type": "document" if media_type == "application/pdf" else "image",
                 "source": {"type": "base64", "media_type": media_type, "data": base64.b64encode(data).decode()}}
        with self.client.messages.stream(
            model=model, max_tokens=max_tokens, system=system,
            messages=[{"role": "user", "content": [block, {"type": "text", "text": instruction}]}],
            output_config={"effort": effort},
        ) as stream:
            r = stream.get_final_message()
        self._log(model, purpose, r)
        if r.stop_reason == "refusal":
            raise LLMError("transcription refused")
        return "".join(b.text for b in r.content if b.type == "text")

    def web_research(self, *, model, purpose, system, ask, final, schema, max_searches, attempts=5):
        """In two steps: free searches (server web_search tool), then classification in the imposed format (with an
        output format imposed from the start, the model skips the search and guesses)."""
        messages: list[dict] = [{"role": "user", "content": ask}]
        tool = {"type": "web_search_20260209", "name": "web_search", "max_uses": max_searches}
        searches = 0
        try:
            for _ in range(attempts):
                costs.check_budget(purpose)
                r = self.client.messages.create(model=model, max_tokens=16000, system=system, messages=messages,
                                                tools=[tool], output_config={"effort": "medium"})
                searches += self._log(model, purpose, r).web_searches
                messages.append({"role": "assistant", "content": r.content})
                if r.stop_reason != "pause_turn":  # long server-side turn: resume it as is
                    break
            if r.stop_reason == "refusal":
                raise LLMError("counterparty search refused")
            messages.append({"role": "user", "content": final})
            r = self.client.messages.parse(model=model, max_tokens=16000, system=system, messages=messages,
                                           tools=[tool], output_config={"effort": "low"}, output_format=schema)
            searches += self._log(model, purpose, r).web_searches
        finally:
            costs.log_searches(searches, purpose)
        if r.stop_reason == "refusal":
            raise LLMError("counterparty classification refused")
        if r.parsed_output is None:
            raise LLMError(f"incomplete answer (stop={r.stop_reason})")
        return r.parsed_output

    def tool_loop(self, system, user, schema, purpose, tool_defs, run_tool, steps=10, used=None, model=None, web=0,
                  effort="medium", stats=None, messages=None, max_cost=None, web_per_call=None):
        """Model with (read) tools until a structured answer. `used` receives the names of the tools called
        ("web_search" / "web_fetch" included). web = web searches allowed for the whole exchange (0: no
        web). stats receives cost ($), searches and pages read. max_cost ($): beyond it, no more tools, it answers
        with what it has. Cache: points on our last tool (the web tools, whose max_uses drops after a
        search, come after), on the instructions, and automatic on the end of the exchange (each step reads the
        previous ones again at 0.1x). run_tool(name, arguments) -> (result, is_error) runs a tool of
        tool_defs."""
        model = model or settings.MODEL_TRIAGE
        messages = messages or [{"role": "user", "content": user}]
        blocks = system_blocks(system)
        tool_defs = tool_defs[:-1] + [{**tool_defs[-1], "cache_control": EPHEMERAL}] if tool_defs else []
        st = stats if stats is not None else {}
        st.setdefault("cost", 0.0)
        st.setdefault("searches", 0)
        st.setdefault("fetches", 0)
        try:
            for _ in range(steps):
                costs.check_budget(purpose)
                left = web - st["searches"]
                if web_per_call:  # a call can chain several server-side searches: bound it so that the cost
                    left = min(left, web_per_call)  # cap is checked often
                defs = tool_defs + (web_tools(model, left) if left > 0 else [])
                stop = max_cost is not None and st["cost"] >= max_cost
                r = self.client.messages.parse(
                    model=model, max_tokens=16000 if model != settings.MODEL_TRIAGE else 8000, system=blocks,
                    messages=messages, tools=defs, output_config={"effort": effort}, output_format=schema,
                    extra_body={"cache_control": EPHEMERAL},  # automatic cache (SDK 2.6 does not have the parameter)
                    **({"tool_choice": {"type": "none"}} if stop else {}),
                )
                u = self._log(model, purpose, r)
                st["cost"] += costs.cost_of(model, u)
                n_s, n_f = u.web_searches, u.web_fetches
                if n_s or n_f:
                    st["searches"] += n_s
                    st["fetches"] += n_f
                    st["cost"] += n_s * settings.WEB_SEARCH_PRICE
                    costs.log_searches(n_s, purpose)
                    if used is not None:
                        used += ["web_search"] * n_s + ["web_fetch"] * n_f
                if r.stop_reason == "refusal":
                    raise LLMError("request refused by the model")
                if r.stop_reason == "pause_turn":  # long server-side turn (searches): resume it as is
                    messages.append({"role": "assistant", "content": r.content})
                    continue
                if r.stop_reason != "tool_use":
                    if r.parsed_output is None:
                        raise LLMError(f"incomplete answer (stop={r.stop_reason})")
                    return r.parsed_output
                messages.append({"role": "assistant", "content": r.content})
                results = []
                for b in r.content:
                    if b.type == "tool_use":
                        if used is not None:
                            used.append(b.name)
                        out, err = run_tool(b.name, b.input)
                        results.append({"type": "tool_result", "tool_use_id": b.id, "content": out, "is_error": err})
                messages.append({"role": "user", "content": results})
            raise LLMError("too many search steps without an answer")
        finally:
            log.info("%s: %.4f $, %d web search(es), %d page(s)", purpose, st["cost"], st["searches"], st["fetches"])

    def ping(self, model: str) -> tuple[str, int, int]:
        """Minimal call (check): (model that answered, input tokens, output tokens). Client with the SDK's default
        retries."""
        r = anthropic.Anthropic().messages.create(
            model=model, max_tokens=50, output_config={"effort": "low"},
            messages=[{"role": "user", "content": "Just answer OK."}])
        return r.model, r.usage.input_tokens, r.usage.output_tokens


costs.TRANSIENT_CHECKS.append(anthropic_transient)
