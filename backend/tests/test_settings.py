import json
import pytest

from providers import runtime_config


@pytest.fixture(autouse=True)
def clean_runtime_overrides():
    """Each test starts and ends with no dashboard overrides cached."""
    runtime_config.set_overrides({})
    yield
    runtime_config.set_overrides({})


@pytest.mark.asyncio
async def test_get_llm_settings_masks_keys(async_client):
    res = await async_client.get("/api/v1/settings/llm")
    assert res.status_code == 200
    data = res.json()
    assert data["llm_mode"] in ("online", "hybrid", "local")
    assert data["llm_provider"] in ("gemini", "claude")
    assert isinstance(data["has_gemini_key"], bool)
    assert isinstance(data["has_anthropic_key"], bool)
    # Secrets are never part of the response shape
    assert "gemini_api_key" not in data
    assert "anthropic_api_key" not in data


@pytest.mark.asyncio
async def test_put_llm_settings_encrypts_and_merges(async_client, db_session):
    from sqlalchemy import select
    from lake.models import AppSetting

    # 1. Switch provider to Claude with a key
    res = await async_client.put("/api/v1/settings/llm", json={
        "llm_provider": "claude",
        "anthropic_api_key": "sk-test-secret-123",
    })
    assert res.status_code == 200
    data = res.json()
    assert data["llm_provider"] == "claude"
    assert data["has_anthropic_key"] is True

    # The raw key never appears in the stored row — encrypted at rest
    row = (await db_session.execute(
        select(AppSetting).where(AppSetting.key == runtime_config.LLM_SETTINGS_KEY)
    )).scalar_one()
    assert "sk-test-secret-123" not in json.dumps(row.value)
    assert row.value.get("anthropic_api_key_enc")

    # And it decrypts back through the runtime config
    cfg = runtime_config.effective_llm_config()
    assert cfg["anthropic_api_key"] == "sk-test-secret-123"

    # 2. Partial update merges (mode changes, provider + key stay)
    res = await async_client.put("/api/v1/settings/llm", json={"llm_mode": "hybrid"})
    data = res.json()
    assert data["llm_mode"] == "hybrid"
    assert data["llm_provider"] == "claude"
    assert data["has_anthropic_key"] is True

    # 3. Empty string clears the key
    res = await async_client.put("/api/v1/settings/llm", json={"anthropic_api_key": ""})
    assert res.json()["has_anthropic_key"] is False


@pytest.mark.asyncio
async def test_put_rejects_invalid_values(async_client):
    res = await async_client.put("/api/v1/settings/llm", json={"llm_mode": "cloudy"})
    assert res.status_code == 422
    res = await async_client.put("/api/v1/settings/llm", json={"llm_provider": "openai"})
    assert res.status_code == 422


@pytest.mark.asyncio
async def test_connection_test_claude_without_key(async_client):
    res = await async_client.post("/api/v1/settings/llm/test", json={"target": "claude"})
    assert res.status_code == 200
    data = res.json()
    assert data["ok"] is False
    assert "key" in data["detail"].lower()


@pytest.mark.asyncio
async def test_connection_test_ollama_unreachable(async_client):
    runtime_config.set_overrides({"ollama_url": "http://127.0.0.1:1"})  # nothing listens here
    res = await async_client.post("/api/v1/settings/llm/test", json={"target": "ollama"})
    assert res.status_code == 200
    data = res.json()
    assert data["ok"] is False
    assert "not reachable" in data["detail"].lower()
