"""Language models:
- provider.py: the `Provider` interface and `AnthropicProvider` (the only module that talks to the anthropic SDK);
- costs.py: prices, `llm_usage` log, daily budget (circuit breaker), `BudgetExceeded`, `transient`;
- schemas.py: structured outputs (pydantic);
- prompts/: instructions as files (templates with `{owner_name}`...), read once;
- tasks.py: the tasks (triage(), review(), draft(), learn_facts()...).

Importing the package loads the provider, which registers its transient failures with costs.transient.
"""
from . import provider as provider
