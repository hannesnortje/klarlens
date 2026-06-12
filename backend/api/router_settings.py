import logging
from typing import Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lake.database import get_db
from lake.models import AppSetting
from api.auth import get_current_user
from gateway.crypto import encrypt_str
from providers import runtime_config

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/settings", tags=["Settings"],
                   dependencies=[Depends(get_current_user)])


class LLMSettingsResponse(BaseModel):
    llm_mode: str
    llm_provider: str
    claude_model: str
    gemini_model: str
    ollama_url: str
    local_model: str
    local_embedding_model: str
    # Secrets are never returned — only whether one is configured.
    has_gemini_key: bool
    has_anthropic_key: bool


class LLMSettingsUpdate(BaseModel):
    """Partial update; omitted fields keep their current value.

    For the API keys: omitted = unchanged, empty string = clear the stored key.
    """
    llm_mode: Optional[str] = Field(default=None, pattern="^(online|hybrid|local)$")
    llm_provider: Optional[str] = Field(default=None, pattern="^(gemini|claude)$")
    claude_model: Optional[str] = None
    gemini_model: Optional[str] = None
    ollama_url: Optional[str] = None
    local_model: Optional[str] = None
    local_embedding_model: Optional[str] = None
    gemini_api_key: Optional[str] = None
    anthropic_api_key: Optional[str] = None


class LLMTestRequest(BaseModel):
    target: str = Field(pattern="^(ollama|gemini|claude)$")


def _to_response() -> LLMSettingsResponse:
    cfg = runtime_config.effective_llm_config()
    return LLMSettingsResponse(
        llm_mode=cfg["llm_mode"],
        llm_provider=cfg["llm_provider"],
        claude_model=cfg["claude_model"],
        gemini_model=cfg["gemini_model"],
        ollama_url=cfg["ollama_url"],
        local_model=cfg["local_model"],
        local_embedding_model=cfg["local_embedding_model"],
        has_gemini_key=bool(cfg["gemini_api_key"]),
        has_anthropic_key=bool(cfg["anthropic_api_key"]),
    )


@router.get("/llm", response_model=LLMSettingsResponse)
async def get_llm_settings():
    """Effective LLM configuration (dashboard overrides merged over defaults).
    API keys are masked — only their presence is reported."""
    await runtime_config.refresh_overrides()
    return _to_response()


@router.put("/llm", response_model=LLMSettingsResponse)
async def update_llm_settings(payload: LLMSettingsUpdate, db: AsyncSession = Depends(get_db)):
    """Partially update the dashboard LLM settings. Keys are encrypted at rest;
    changes apply immediately (the worker converges within seconds)."""
    res = await db.execute(select(AppSetting).where(AppSetting.key == runtime_config.LLM_SETTINGS_KEY))
    row = res.scalar_one_or_none()
    value = dict(row.value) if row and row.value else {}

    update = payload.model_dump(exclude_unset=True)

    for field in runtime_config.PLAIN_FIELDS:
        if field in update and update[field] is not None:
            value[field] = update[field]

    for plain_name, enc_name in runtime_config.SECRET_FIELDS.items():
        if plain_name in update and update[plain_name] is not None:
            secret = update[plain_name].strip()
            if secret:
                value[enc_name] = encrypt_str(secret)
            else:
                value.pop(enc_name, None)  # empty string clears the key

    if row:
        row.value = value
    else:
        db.add(AppSetting(key=runtime_config.LLM_SETTINGS_KEY, value=value))
    await db.commit()

    # Apply to this process immediately; other processes converge via TTL.
    runtime_config.set_overrides(value)
    return _to_response()


@router.post("/llm/test")
async def test_llm_connection(payload: LLMTestRequest):
    """Cheap connectivity check for the configured providers."""
    await runtime_config.refresh_overrides()
    cfg = runtime_config.effective_llm_config()

    if payload.target == "ollama":
        url = cfg["ollama_url"].rstrip("/")
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.get(f"{url}/api/tags")
                resp.raise_for_status()
                installed = [m.get("name", "").split(":")[0] for m in resp.json().get("models", [])]
        except Exception as e:
            return {"ok": False, "detail": f"Ollama not reachable at {url}: {e}"}

        def check(model):
            return {"model": model, "installed": model.split(":")[0] in installed,
                    "hint": None if model.split(":")[0] in installed else f"ollama pull {model}"}

        return {
            "ok": True,
            "detail": f"Ollama reachable at {url}",
            "models": [check(cfg["local_model"]), check(cfg["local_embedding_model"])],
        }

    if payload.target == "gemini":
        if not cfg["gemini_api_key"]:
            return {"ok": False, "detail": "No Gemini API key configured."}
        try:
            from google import genai
            client = genai.Client(api_key=cfg["gemini_api_key"])
            import asyncio
            await asyncio.to_thread(lambda: next(iter(client.models.list()), None))
            return {"ok": True, "detail": "Gemini API key is valid."}
        except Exception as e:
            return {"ok": False, "detail": f"Gemini check failed: {e}"}

    # claude
    if not cfg["anthropic_api_key"]:
        return {"ok": False, "detail": "No Anthropic API key configured."}
    try:
        from anthropic import AsyncAnthropic
        client = AsyncAnthropic(api_key=cfg["anthropic_api_key"])
        # count_tokens is free and validates auth + model access
        await client.messages.count_tokens(
            model=cfg["claude_model"],
            messages=[{"role": "user", "content": "ping"}],
        )
        return {"ok": True, "detail": f"Anthropic API key is valid for {cfg['claude_model']}."}
    except Exception as e:
        return {"ok": False, "detail": f"Claude check failed: {e}"}
