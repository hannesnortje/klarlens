import abc
import asyncio
import logging
import os
import random
from typing import List, Optional
from google import genai
from google.genai import types

from api.schemas import StageBEvaluation
from providers import runtime_config

logger = logging.getLogger(__name__)

# Demo answer streamed by cloud providers when no API key is configured
SIMULATED_CHAT_RESPONSE = (
    "Based on the emails in your active inbox, I have identified several prospective projects. "
    "[1] Alice Mueller (Mueller Logistics) is looking for a quote to build an iOS and Android delivery app. "
    "[2] Sarah Connor (Connor Fitness) also requested a call to discuss building a new eCommerce shopify webstore. "
    "Both of these present high-urgency business opportunities."
)


# Confidence reported by the keyword fallback. Deliberately LOW: this is a crude
# heuristic standing in for a real model judgment (no LLM reachable, or it timed
# out), so it must never masquerade as a confident classification. Anything it
# surfaces as a lead should be treated as "needs review", not acted on blindly.
FALLBACK_CONFIDENCE = 0.3

# Strong project-request signals only. Generic marketing words ("offer", "shop")
# were deliberately removed — they fire on holiday/retail newsletters and produced
# false-positive "Project Proposal / Lead" leads.
_OPPORTUNITY_KEYWORDS = (
    "quote", "quotation", "rfq", "proposal", "projekt", "inquiry", "inquired",
    "development project", "software project", "scope of work",
)


def rule_based_evaluation(email_body: str) -> StageBEvaluation:
    """Deterministic keyword fallback used when no LLM is reachable (missing key or
    provider error/timeout). Shared by all providers so the simulation logic lives
    in one place. Results carry a LOW confidence so the operator knows the LLM did
    not actually classify the email — see FALLBACK_CONFIDENCE.
    """
    category = "Newsletter / Digest"
    is_opp = False
    urg = 1
    intent = "General announcement, announcement digest or promotion."
    summary = "Automatic marketing message or update."
    action = "None / Archive"

    body_lower = email_body.lower()
    if any(k in body_lower for k in _OPPORTUNITY_KEYWORDS):
        category = "Project Proposal / Lead"
        is_opp = True
        urg = 4
        intent = "Possible request for a custom software development quote."
        summary = "Possible project proposal inquiry (heuristic match)."
        action = "Review manually to confirm — low-confidence keyword match."
    elif any(k in body_lower for k in ["invoice", "rechnung", "billing", "debited"]):
        category = "Existing Client / Query"
        urg = 3
        intent = "Billing query or invoice transmission."
        summary = "Billing query."
        action = "Verify billing details and route to finance."
    elif any(k in body_lower for k in ["abwesenheit", "urlaub", "office"]):
        category = "Administrative / Internal"
        urg = 2
        intent = "Out of office automatic message."
        summary = "Automatic out of office responder."
        action = "No action required."

    return StageBEvaluation(
        category=category,
        sender_intent=intent,
        is_business_opportunity=is_opp,
        urgency=urg,
        summary=summary,
        suggested_action=action,
        confidence=FALLBACK_CONFIDENCE,
    )


class LLMProvider(abc.ABC):
    """
    Abstract interface for LLM operations (Embeddings, classification, and chat).
    Allows local models (Ollama/vLLM) and other cloud APIs to be swapped in.
    """
    @abc.abstractmethod
    async def get_embedding(self, text: str) -> List[float]:
        """Generate high-dimensional vector embeddings for a given text."""
        pass

    @abc.abstractmethod
    async def evaluate_email(self, email_body: str, rubric_prompt: str) -> StageBEvaluation:
        """Run Stage B relevance classification on an email body using the specified rubric."""
        pass

    @abc.abstractmethod
    def chat_stream(self, prompt: str):
        """Asynchronously stream tokens back from the LLM for a given prompt."""
        pass

    @abc.abstractmethod
    async def generate_text(self, prompt: str) -> str:
        """Generate text response from a prompt."""
        pass


class GeminiProvider(LLMProvider):
    """
    Gemini API implementation using the google-genai SDK.
    """
    def __init__(self, model_name: str = "gemini-2.5-flash", embedding_model: str = "gemini-embedding-2",
                 api_key: Optional[str] = None):
        self.model_name = model_name
        self.embedding_model = embedding_model

        api_key = api_key if api_key is not None else os.getenv("GEMINI_API_KEY")
        if not api_key or api_key == "your-gemini-api-key-here":
            logger.warning("Gemini API key not configured. GeminiProvider will run in simulation mode.")
            self.client = None
        else:
            self.client = genai.Client(api_key=api_key)

    async def get_embedding(self, text: str) -> List[float]:
        """
        Generate embedding vector using gemini-embedding-2.
        If API Key is missing, yields a deterministic simulated vector.
        """
        if not text.strip():
            return [0.0] * 384

        # Check if we should run in simulation mode
        if not self.client:
            # Generate a reproducible mock embedding based on text hash
            random.seed(hash(text))
            return [random.uniform(-0.1, 0.1) for _ in range(384)]

        truncated_text = text[:8000]

        def _embed():
            response = self.client.models.embed_content(
                model=self.embedding_model,
                contents=truncated_text
            )
            return response.embeddings[0].values

        import asyncio
        embedding = await asyncio.to_thread(_embed)
        
        if len(embedding) > 384:
            embedding = embedding[:384]
        elif len(embedding) < 384:
            embedding = embedding + [0.0] * (384 - len(embedding))
            
        return embedding

    async def evaluate_email(self, email_body: str, rubric_prompt: str) -> StageBEvaluation:
        """
        Run structured Stage B evaluation.
        If API Key is missing, evaluates using keywords for demo simulation.
        """
        if not self.client:
            # Simulated rule-based classifier fallback (no API key configured)
            return rule_based_evaluation(email_body)

        prompt = f"""
You are an expert business intelligence assistant. Your task is to evaluate the following email against the provided business rubric.

### BUSINESS RUBRIC:
{rubric_prompt}

### EMAIL TO EVALUATE:
{email_body}

Analyze the email carefully and output your evaluation matching the requested JSON structure.
"""
        def _generate():
            response = self.client.models.generate_content(
                model=self.model_name,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=StageBEvaluation,
                    temperature=0.1,
                )
            )
            return response.text

        import asyncio
        import json
        raw_json = await asyncio.to_thread(_generate)
        parsed_data = json.loads(raw_json)
        return StageBEvaluation(**parsed_data)

    async def chat_stream(self, prompt: str):
        """
        Asynchronously stream tokens back from Gemini.
        If API Key is missing, streams a simulated response based on the prompt.
        """
        import asyncio

        if not self.client:
            # Simulation Chat response stream — yield tokens word-by-word
            for word in SIMULATED_CHAT_RESPONSE.split(" "):
                yield word + " "
                await asyncio.sleep(0.06)
            return

        import queue
        import threading

        q = queue.Queue()

        def worker():
            try:
                response_stream = self.client.models.generate_content_stream(
                    model=self.model_name,
                    contents=prompt
                )
                for chunk in response_stream:
                    if chunk.text:
                        q.put(chunk.text)
            except Exception as e:
                q.put(e)
            finally:
                q.put(None)

        threading.Thread(target=worker, daemon=True).start()

        while True:
            try:
                val = q.get_nowait()
                if val is None:
                    break
                if isinstance(val, Exception):
                    raise val
                yield val
            except queue.Empty:
                await asyncio.sleep(0.02)

    async def generate_text(self, prompt: str) -> str:
        """Generate text from a prompt using Gemini."""
        if not self.client:
            return ""
        
        def _generate():
            response = self.client.models.generate_content(
                model=self.model_name,
                contents=prompt,
                config=types.GenerateContentConfig(
                    temperature=0.1,
                )
            )
            return response.text

        import asyncio
        return await asyncio.to_thread(_generate)


class OllamaProvider(LLMProvider):
    """
    Ollama Provider running models locally on the machine.
    """
    def __init__(self, ollama_url: Optional[str] = None, model: Optional[str] = None,
                 embedding_model: Optional[str] = None, timeout: Optional[float] = None):
        self.ollama_url = (ollama_url or os.getenv("OLLAMA_URL", "http://ollama:11434")).rstrip("/")
        self.model = model or os.getenv("LOCAL_MODEL", "gemma2")
        self.embedding_model = embedding_model or os.getenv("LOCAL_EMBEDDING_MODEL", "all-minilm")
        # Generous default: local CPU inference of a chat model can take >100s, far
        # longer than a cloud call. A too-short timeout silently drops every eval to
        # the keyword fallback. Override with OLLAMA_TIMEOUT (seconds).
        self.timeout = timeout if timeout is not None else float(os.getenv("OLLAMA_TIMEOUT", "180"))

    async def get_embedding(self, text: str) -> List[float]:
        if not text.strip():
            return [0.0] * 384

        model = self.embedding_model
        ollama_url = self.ollama_url

        try:
            import httpx
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(
                    f"{ollama_url}/api/embeddings",
                    json={"model": model, "prompt": text}
                )
                if resp.status_code == 200:
                    embedding = resp.json().get("embedding", [])
                    if len(embedding) > 384:
                        return embedding[:384]
                    elif len(embedding) < 384:
                        return embedding + [0.0] * (384 - len(embedding))
                    return embedding
        except Exception as e:
            logger.warning("[Ollama] Embedding failed: %s. Falling back to mock embedding.", e)
            
        # Fallback to reproducible mock embedding
        random.seed(hash(text))
        return [random.uniform(-0.1, 0.1) for _ in range(384)]

    async def evaluate_email(self, email_body: str, rubric_prompt: str) -> StageBEvaluation:
        model = self.model
        ollama_url = self.ollama_url

        prompt = f"""
        Evaluate the following email against the business rubric and return a JSON object.
        
        ### RUBRIC:
        {rubric_prompt}
        
        ### EMAIL:
        {email_body}
        
        You MUST output a valid JSON object matching the schema below.
        JSON Schema fields:
        - category: string
        - sender_intent: string
        - is_business_opportunity: boolean
        - urgency: integer (1 to 5)
        - summary: string
        - suggested_action: string
        - confidence: float (0.0 to 1.0)
        
        JSON:
        """
        
        try:
            import httpx
            import json
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(
                    f"{ollama_url}/api/generate",
                    json={
                        "model": model,
                        "prompt": prompt,
                        "format": "json",
                        "stream": False
                    }
                )
                if resp.status_code == 200:
                    res_text = resp.json().get("response", "")
                    data = json.loads(res_text)
                    return StageBEvaluation(
                        category=data.get("category", "General"),
                        sender_intent=data.get("sender_intent", "Unknown"),
                        is_business_opportunity=bool(data.get("is_business_opportunity", False)),
                        urgency=int(data.get("urgency", 1)),
                        summary=data.get("summary", ""),
                        suggested_action=data.get("suggested_action", ""),
                        confidence=float(data.get("confidence", 0.5))
                    )
        except Exception as e:
            logger.warning("[Ollama] Triage evaluation failed: %s. Falling back to rule-based evaluation.", e)

        # Shared deterministic fallback (same logic as the no-key simulation path)
        return rule_based_evaluation(email_body)

    async def chat_stream(self, prompt: str):
        model = self.model
        ollama_url = self.ollama_url

        try:
            import httpx
            import json
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                async with client.stream(
                    "POST",
                    f"{ollama_url}/api/generate",
                    json={"model": model, "prompt": prompt, "stream": True}
                ) as r:
                    async for line in r.aiter_lines():
                        if line.strip():
                            try:
                                data = json.loads(line)
                                token = data.get("response", "")
                                if token:
                                    yield token
                            except Exception:
                                pass
        except Exception as e:
            logger.warning("[Ollama] Chat stream failed: %s. Falling back to mock stream.", e)
            sim_response = "I am operating in local simulation mode. Ollama model is offline."
            for word in sim_response.split(" "):
                yield word + " "
                await asyncio.sleep(0.02)

    async def generate_text(self, prompt: str) -> str:
        """Generate text from a prompt using Ollama."""
        model = self.model
        ollama_url = self.ollama_url

        try:
            import httpx
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(
                    f"{ollama_url}/api/generate",
                    json={
                        "model": model,
                        "prompt": prompt,
                        "stream": False
                    }
                )
                if resp.status_code == 200:
                    return resp.json().get("response", "")
        except Exception as e:
            logger.warning("[Ollama] generate_text failed: %s", e)
        return ""


class ClaudeProvider(LLMProvider):
    """
    Anthropic Claude implementation (official `anthropic` SDK).

    Anthropic offers no embeddings API, so embeddings are delegated to an
    injected embedder (local Ollama by default) — with Claude selected, the
    only external recipient of (pseudonymised) text is Anthropic.

    The API key must be passed explicitly (dashboard-managed settings); the
    SDK's implicit ANTHROPIC_API_KEY env pickup is deliberately not used so a
    development shell's Claude Code credential can never be billed silently.
    """
    def __init__(self, api_key: str = "", model: str = "claude-haiku-4-5",
                 embedder: Optional[LLMProvider] = None):
        self.model = model
        self.embedder = embedder or OllamaProvider()

        if not api_key:
            logger.warning("Anthropic API key not configured. ClaudeProvider will run in simulation mode.")
            self.client = None
        else:
            from anthropic import AsyncAnthropic
            self.client = AsyncAnthropic(api_key=api_key)

    async def get_embedding(self, text: str) -> List[float]:
        return await self.embedder.get_embedding(text)

    async def evaluate_email(self, email_body: str, rubric_prompt: str) -> StageBEvaluation:
        if not self.client:
            return rule_based_evaluation(email_body)

        prompt = f"""
You are an expert business intelligence assistant. Your task is to evaluate the following email against the provided business rubric.

### BUSINESS RUBRIC:
{rubric_prompt}

### EMAIL TO EVALUATE:
{email_body}

Analyze the email carefully and output your evaluation matching the requested JSON structure.
"""
        try:
            response = await self.client.messages.parse(
                model=self.model,
                max_tokens=2048,
                messages=[{"role": "user", "content": prompt}],
                output_format=StageBEvaluation,
            )
            if response.parsed_output is not None:
                return response.parsed_output
            logger.warning("[Claude] evaluate_email returned no parsed output. Falling back to rule-based evaluation.")
        except Exception as e:
            logger.warning("[Claude] Triage evaluation failed: %s. Falling back to rule-based evaluation.", e)

        return rule_based_evaluation(email_body)

    async def chat_stream(self, prompt: str):
        if not self.client:
            for word in SIMULATED_CHAT_RESPONSE.split(" "):
                yield word + " "
                await asyncio.sleep(0.06)
            return

        try:
            async with self.client.messages.stream(
                model=self.model,
                max_tokens=2048,
                messages=[{"role": "user", "content": prompt}],
            ) as stream:
                async for text in stream.text_stream:
                    yield text
        except Exception as e:
            logger.warning("[Claude] Chat stream failed: %s. Falling back to mock stream.", e)
            for word in "The Claude chat service is currently unavailable.".split(" "):
                yield word + " "
                await asyncio.sleep(0.02)

    async def generate_text(self, prompt: str) -> str:
        if not self.client:
            return ""

        try:
            response = await self.client.messages.create(
                model=self.model,
                max_tokens=2048,
                messages=[{"role": "user", "content": prompt}],
            )
            return next((b.text for b in response.content if b.type == "text"), "")
        except Exception as e:
            logger.warning("[Claude] generate_text failed: %s", e)
            return ""


class HybridProvider(LLMProvider):
    """
    Hybrid Sovereignty Provider: routes embeddings locally via Ollama,
    and runs evaluations and chat streams online (Gemini or Claude).
    """
    def __init__(self, online: Optional[LLMProvider] = None, local: Optional[LLMProvider] = None):
        self.local = local or OllamaProvider()
        self.online = online or GeminiProvider()

    async def get_embedding(self, text: str) -> List[float]:
        return await self.local.get_embedding(text)

    async def evaluate_email(self, email_body: str, rubric_prompt: str) -> StageBEvaluation:
        return await self.online.evaluate_email(email_body, rubric_prompt)

    async def chat_stream(self, prompt: str):
        async for token in self.online.chat_stream(prompt):
            yield token

    async def generate_text(self, prompt: str) -> str:
        return await self.online.generate_text(prompt)


def get_llm_mode() -> str:
    """Effective LLM mode: dashboard settings merged over environment defaults.

    Sync — uses the runtime-config cache, refreshed by any provider call
    (so callers like the websocket handler can stay synchronous).
    """
    return runtime_config.effective_llm_config()["llm_mode"]


def _build_provider(cfg: dict) -> LLMProvider:
    """Construct the concrete provider tree for an effective config snapshot."""
    ollama = OllamaProvider(
        ollama_url=cfg["ollama_url"],
        model=cfg["local_model"],
        embedding_model=cfg["local_embedding_model"],
    )

    if cfg["llm_mode"] == "local":
        logger.info("LLM provider resolved: Local-Only (Ollama, model=%s)", cfg["local_model"])
        return ollama

    if cfg["llm_provider"] == "claude":
        online: LLMProvider = ClaudeProvider(
            api_key=cfg["anthropic_api_key"],
            model=cfg["claude_model"],
            embedder=ollama,  # Anthropic has no embeddings API
        )
        vendor = f"Claude ({cfg['claude_model']}) + local embeddings"
    else:
        online = GeminiProvider(
            model_name=cfg["gemini_model"],
            api_key=cfg["gemini_api_key"],
        )
        vendor = f"Gemini ({cfg['gemini_model']})"

    if cfg["llm_mode"] == "hybrid":
        logger.info("LLM provider resolved: Hybrid (Ollama embeddings + %s)", vendor)
        return HybridProvider(online=online, local=ollama)

    logger.info("LLM provider resolved: Online (%s)", vendor)
    return online


class RuntimeLLMProvider(LLMProvider):
    """Stable proxy that resolves the concrete provider from the runtime
    settings on every call. Module-level `llm_provider` imports keep working,
    while dashboard changes take effect without restarts (immediately in the
    writing process, within the TTL elsewhere)."""

    def __init__(self):
        self._snapshot = None
        self._provider: Optional[LLMProvider] = None

    async def _resolve(self) -> LLMProvider:
        await runtime_config.refresh_overrides()
        cfg = runtime_config.effective_llm_config()
        snapshot = tuple(sorted(cfg.items()))
        if snapshot != self._snapshot:
            self._provider = _build_provider(cfg)
            self._snapshot = snapshot
        return self._provider

    async def get_embedding(self, text: str) -> List[float]:
        return await (await self._resolve()).get_embedding(text)

    async def evaluate_email(self, email_body: str, rubric_prompt: str) -> StageBEvaluation:
        return await (await self._resolve()).evaluate_email(email_body, rubric_prompt)

    async def chat_stream(self, prompt: str):
        provider = await self._resolve()
        async for token in provider.chat_stream(prompt):
            yield token

    async def generate_text(self, prompt: str) -> str:
        return await (await self._resolve()).generate_text(prompt)


_cached_provider = None

def get_llm_provider() -> LLMProvider:
    """Return the process-wide runtime-resolving provider proxy."""
    global _cached_provider
    if _cached_provider is None:
        _cached_provider = RuntimeLLMProvider()
    return _cached_provider
