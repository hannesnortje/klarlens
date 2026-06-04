import abc
import os
import random
from typing import List, Optional
from google import genai
from google.genai import types

from api.schemas import StageBEvaluation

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


class GeminiProvider(LLMProvider):
    """
    Gemini API implementation using the google-genai SDK.
    """
    def __init__(self, model_name: str = "gemini-2.5-flash", embedding_model: str = "text-embedding-004"):
        self.model_name = model_name
        self.embedding_model = embedding_model
        
        # genai.Client picks up GEMINI_API_KEY from environment automatically
        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key or api_key == "your-gemini-api-key-here":
            print("WARNING: GEMINI_API_KEY not set. GeminiProvider will run in simulation mode.")
            self.client = None
        else:
            self.client = genai.Client()

    async def get_embedding(self, text: str) -> List[float]:
        """
        Generate embedding vector using text-embedding-004.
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
            # Simulated Rule-based Classifier Fallback
            category = "Newsletter / Digest"
            is_opp = False
            urg = 1
            intent = "General announcement, announcement digest or promotion."
            summary = "Automatic marketing message or update."
            action = "None / Archive"

            body_lower = email_body.lower()
            if any(k in body_lower for k in ["quote", "offer", "projekt", "development", "shop", "inquiry", "inquired"]):
                category = "Project Proposal / Lead"
                is_opp = True
                urg = 4
                intent = "Sender wants to request a custom software development quote."
                summary = "Project development proposal inquiry."
                action = "Schedule a follow-up call with the client."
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
                confidence=0.95
            )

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
            # Simulation Chat response stream
            sim_response = (
                "Based on the emails in your active inbox, I have identified several prospective projects. "
                "[1] Alice Mueller (Mueller Logistics) is looking for a quote to build an iOS and Android delivery app. "
                "[2] Sarah Connor (Connor Fitness) also requested a call to discuss building a new eCommerce shopify webstore. "
                "Both of these present high-urgency business opportunities."
            )
            
            # Yield tokens word-by-word
            for word in sim_response.split(" "):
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
