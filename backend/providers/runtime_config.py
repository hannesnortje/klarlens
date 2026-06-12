"""Runtime LLM configuration: dashboard-managed settings stored in the DB,
merged over environment defaults.

The dashboard (AI Settings view) writes one AppSetting row (key="llm");
API keys inside it are encrypted with gateway.crypto. Both the API process
and the RQ worker read through a small TTL cache, so settings changes apply
without restarts (immediately in the process that wrote them via
invalidate(); within ~TTL seconds elsewhere).

The Anthropic key deliberately has NO environment fallback: a development
shell may carry Claude Code's own ANTHROPIC_API_KEY, and klarlens must never
silently bill that credential. The key must be entered in the dashboard.
"""
import os
import time
import logging
from typing import Any, Dict

from gateway.crypto import decrypt_str

logger = logging.getLogger(__name__)

LLM_SETTINGS_KEY = "llm"
TTL_SECONDS = 10.0

# Dashboard-settable plain fields; secrets are stored under the *_enc names.
PLAIN_FIELDS = [
    "llm_mode", "llm_provider", "claude_model", "gemini_model",
    "ollama_url", "local_model", "local_embedding_model",
]
SECRET_FIELDS = {
    "gemini_api_key": "gemini_api_key_enc",
    "anthropic_api_key": "anthropic_api_key_enc",
}

_overrides: Dict[str, Any] = {}
_loaded_at: float = 0.0


def invalidate() -> None:
    """Force the next refresh to re-read the DB (called after settings writes)."""
    global _loaded_at
    _loaded_at = 0.0


def set_overrides(value: Dict[str, Any]) -> None:
    """Apply freshly-written settings to this process immediately (the writer
    shouldn't wait for its own DB round-trip; other processes converge via TTL)."""
    global _overrides, _loaded_at
    _overrides = dict(value)
    _loaded_at = time.monotonic()


async def refresh_overrides(force: bool = False) -> None:
    """Reload the dashboard overrides from the DB if the cache is stale."""
    global _overrides, _loaded_at
    now = time.monotonic()
    if not force and (now - _loaded_at) < TTL_SECONDS:
        return

    try:
        from sqlalchemy import select
        from lake.database import AsyncSessionLocal
        from lake.models import AppSetting

        async with AsyncSessionLocal() as session:
            res = await session.execute(
                select(AppSetting).where(AppSetting.key == LLM_SETTINGS_KEY)
            )
            row = res.scalar_one_or_none()
            _overrides = dict(row.value) if row and row.value else {}
    except Exception as e:
        # DB unavailable (e.g. unit tests) — keep previous values, no retry storm
        logger.debug("LLM settings refresh skipped (%s); keeping cached values.", e)

    _loaded_at = now


def current_overrides() -> Dict[str, Any]:
    return _overrides


def _decrypted_secret(overrides: Dict[str, Any], enc_field: str) -> str:
    enc = overrides.get(enc_field)
    if not enc:
        return ""
    try:
        return decrypt_str(enc)
    except Exception:
        logger.warning("Failed to decrypt stored %s; treating as unset.", enc_field)
        return ""


def effective_llm_config() -> Dict[str, Any]:
    """Dashboard overrides merged over environment defaults (sync, cached).

    Call refresh_overrides() first in async contexts to keep it current.
    """
    o = _overrides

    mode = (o.get("llm_mode") or os.getenv("LLM_MODE", "online")).lower().strip()
    if mode not in ("online", "local", "hybrid"):
        mode = "online"

    provider = (o.get("llm_provider") or os.getenv("LLM_PROVIDER", "gemini")).lower().strip()
    if provider not in ("gemini", "claude"):
        provider = "gemini"

    return {
        "llm_mode": mode,
        "llm_provider": provider,
        "claude_model": o.get("claude_model") or os.getenv("CLAUDE_MODEL", "claude-haiku-4-5"),
        "gemini_model": o.get("gemini_model") or os.getenv("GEMINI_MODEL", "gemini-2.5-flash"),
        "ollama_url": o.get("ollama_url") or os.getenv("OLLAMA_URL", "http://ollama:11434"),
        "local_model": o.get("local_model") or os.getenv("LOCAL_MODEL", "gemma2"),
        "local_embedding_model": o.get("local_embedding_model") or os.getenv("LOCAL_EMBEDDING_MODEL", "all-minilm"),
        "gemini_api_key": _decrypted_secret(o, "gemini_api_key_enc") or os.getenv("GEMINI_API_KEY", ""),
        # No env fallback by design — see module docstring.
        "anthropic_api_key": _decrypted_secret(o, "anthropic_api_key_enc"),
    }
