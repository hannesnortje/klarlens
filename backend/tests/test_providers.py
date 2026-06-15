import pytest
from unittest.mock import AsyncMock, MagicMock

from api.schemas import StageBEvaluation
from providers import runtime_config
from providers.llm import (
    ClaudeProvider, GeminiProvider, OllamaProvider, HybridProvider,
    RuntimeLLMProvider, SIMULATED_CHAT_RESPONSE, rule_based_evaluation,
)


@pytest.fixture(autouse=True)
def clean_runtime_overrides():
    runtime_config.set_overrides({})
    yield
    runtime_config.set_overrides({})


@pytest.mark.asyncio
async def test_claude_provider_simulation_without_key():
    provider = ClaudeProvider(api_key="")
    assert provider.client is None
    assert isinstance(provider.embedder, OllamaProvider)

    # Evaluation falls back to the shared rule-based classifier
    body = "We would like a quote for a custom development project."
    result = await provider.evaluate_email(body, "rubric")
    assert result == rule_based_evaluation(body)
    assert result.is_business_opportunity is True

    # Chat streams the simulated demo answer
    tokens = [t async for t in provider.chat_stream("anything")]
    assert "".join(tokens).strip() == SIMULATED_CHAT_RESPONSE

    # generate_text degrades to empty string
    assert await provider.generate_text("anything") == ""


@pytest.mark.asyncio
async def test_claude_provider_parse_path_and_fallback():
    provider = ClaudeProvider(api_key="sk-test")
    expected = StageBEvaluation(
        category="Project Proposal / Lead", sender_intent="wants an app",
        is_business_opportunity=True, urgency=5, summary="s",
        suggested_action="call", confidence=0.9,
    )
    mock_response = MagicMock()
    mock_response.parsed_output = expected
    provider.client = MagicMock()
    provider.client.messages.parse = AsyncMock(return_value=mock_response)

    result = await provider.evaluate_email("body", "rubric")
    assert result == expected
    kwargs = provider.client.messages.parse.call_args.kwargs
    assert kwargs["model"] == "claude-haiku-4-5"
    assert kwargs["output_format"] is StageBEvaluation

    # Any API error falls back to the rule-based classifier
    provider.client.messages.parse = AsyncMock(side_effect=RuntimeError("boom"))
    result = await provider.evaluate_email("invoice attached", "rubric")
    assert result == rule_based_evaluation("invoice attached")


@pytest.mark.asyncio
async def test_runtime_provider_switches_with_settings(monkeypatch):
    monkeypatch.setenv("LLM_MODE", "online")
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    proxy = RuntimeLLMProvider()

    assert isinstance(await proxy._resolve(), GeminiProvider)

    # Dashboard override switches the provider without restart
    runtime_config.set_overrides({"llm_provider": "claude"})
    resolved = await proxy._resolve()
    assert isinstance(resolved, ClaudeProvider)
    assert isinstance(resolved.embedder, OllamaProvider)

    # Hybrid mode wraps the online vendor with local embeddings
    runtime_config.set_overrides({"llm_provider": "claude", "llm_mode": "hybrid"})
    resolved = await proxy._resolve()
    assert isinstance(resolved, HybridProvider)
    assert isinstance(resolved.online, ClaudeProvider)
    assert isinstance(resolved.local, OllamaProvider)

    # Local mode ignores the cloud provider entirely
    runtime_config.set_overrides({"llm_mode": "local"})
    assert isinstance(await proxy._resolve(), OllamaProvider)

    # Unchanged settings → same concrete instance (no rebuild churn)
    first = await proxy._resolve()
    second = await proxy._resolve()
    assert first is second


def test_rule_based_fallback_reports_low_confidence():
    # The heuristic fallback runs when the LLM is unreachable or times out. It
    # must not masquerade as a confident model judgment — even when it does match
    # a real lead, the confidence has to stay low so the operator knows to review.
    result = rule_based_evaluation("We would like a quote for a development project.")
    assert result.is_business_opportunity is True   # still catches obvious leads
    assert result.confidence <= 0.5                  # but clearly low-confidence


def test_rule_based_fallback_ignores_generic_marketing_keywords():
    # Generic marketing words must not fabricate a project lead. This is exactly
    # the false-positive class observed in production (holiday/shop newsletters
    # surfacing as "Project Proposal / Lead").
    result = rule_based_evaluation("Special summer offer! Visit our online shop today.")
    assert result.is_business_opportunity is False
    assert result.category != "Project Proposal / Lead"


def test_ollama_provider_eval_timeout_is_configurable():
    # CPU inference can take >100s; the default must be generous, and overridable.
    assert OllamaProvider().timeout >= 120
    assert OllamaProvider(timeout=240).timeout == 240


@pytest.mark.asyncio
async def test_runtime_config_ollama_values_flow_into_provider():
    runtime_config.set_overrides({
        "llm_mode": "local",
        "ollama_url": "http://my-ollama:9999/",
        "local_model": "mistral",
        "local_embedding_model": "nomic-embed-text",
    })
    proxy = RuntimeLLMProvider()
    provider = await proxy._resolve()
    assert isinstance(provider, OllamaProvider)
    assert provider.ollama_url == "http://my-ollama:9999"
    assert provider.model == "mistral"
    assert provider.embedding_model == "nomic-embed-text"
