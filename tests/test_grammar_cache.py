"""Prompt caching, the conversation's grammar margin, instruction files and transient provider errors."""
from types import SimpleNamespace

from assistant.features.conversation import tools
from assistant.llm import costs, provider, tasks


def test_cache_point_on_the_last_instruction_block():
    blocks = provider.system_blocks(["instructions", "facts"])
    assert [b["text"] for b in blocks] == ["instructions", "facts"]
    assert "cache_control" not in blocks[0] and blocks[1]["cache_control"] == {"type": "ephemeral"}
    assert provider.system_blocks("alone")[0]["cache_control"]


def test_facts_in_the_instructions_not_in_the_context():
    sys_ = tasks.chat_system("- [1] lives in Nicosia")
    assert sys_[0] == tasks.chat_prompt() and "lives in Nicosia" in sys_[1]


def test_cost_with_cache():
    p_in, p_out = costs.settings.PRICES["claude-haiku-5-5"]
    assert abs(costs.token_cost("claude-haiku-5-5", 1e6, 0, 1e6, 1e6) - p_in * (1 + 1.25 + 0.1)) < 1e-9
    u = provider.usage_of(SimpleNamespace(usage=SimpleNamespace(
        input_tokens=100, output_tokens=10, cache_creation_input_tokens=None, cache_read_input_tokens=1000)))
    assert costs.cost_of("claude-haiku-5-5", u) == costs.token_cost("claude-haiku-5-5", 100, 10, 0, 1000)


def test_read_tools_not_strict():
    # in strict mode, their schemas add up to the grammar of llm.schemas.Reply: the conversation exceeded the limit
    # (400)
    assert not any(t.get("strict") for t in tools.TOOLS)


def test_normalized_parameters():
    assert tools.normalize("search_memory", {"query": "x"}) == {"query": "x", "since": None, "until": None}
    assert tools.normalize("read_document", {"document_id": "12", "page": 2, "intruder": 1}) == {"document_id": 12,
                                                                                                  "page": 2}
    assert tools.normalize("search_gmail", None) == {"query": None}


def test_unknown_tool():
    out, err = tools.run("delete_everything", {})
    assert err


def test_instruction_files(cfg, monkeypatch):
    """Each instruction file renders (known placeholders, no stray brace); last newline excluded."""
    from assistant.llm import prompts
    for f in sorted(prompts.DIR.glob("*.md")):
        text = prompts.render(f.stem)
        assert text and not text.endswith("\n") and "{" not in text and "}" not in text, f.name
    assert tasks.triage_prompt().startswith("You sort the emails of ")
    assert "in English" in tasks.chat_prompt()  # the user's language (settings.LANGUAGE)
    assert tasks.GUARD in tasks.triage_prompt()
    monkeypatch.setattr(cfg, "LANGUAGE", "fr")  # rendered once: the cache is cleared to render again
    prompts.render.cache_clear()
    try:
        assert "in French" in tasks.chat_prompt()
    finally:
        prompts.render.cache_clear()


def test_transient_provider_errors():
    import anthropic
    import httpx
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    assert costs.transient(anthropic.APIConnectionError(request=req))
    over = anthropic.APIStatusError("overloaded", response=httpx.Response(529, request=req), body=None)
    assert costs.transient(over)
    bad = anthropic.BadRequestError("schema", response=httpx.Response(400, request=req), body=None)
    assert not costs.transient(bad)
    assert costs.transient(OSError()) and not costs.transient(ValueError())
