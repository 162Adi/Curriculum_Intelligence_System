"""Async provider transport. No synthetic fallback; credentials never enter traces."""
import asyncio
import json
import httpx
from app.core.config import settings


class ModelError(RuntimeError):
    pass


class LLMClient:
    def __init__(self, config=settings, transport=None):
        self.config = config
        self.transport = transport
        self.semaphore = asyncio.Semaphore(config.LLM_MAX_CONCURRENCY)

    def validate_config(self):
        c = self.config
        if c.LLM_PROVIDER not in {"gemini", "openai", "claude", "local"}:
            raise ModelError("Unsupported LLM_PROVIDER. Use gemini, openai, claude, or local.")
        if c.LLM_PROVIDER != "local" and not c.LLM_API_KEY:
            raise ModelError("Set LLM_API_KEY and LLM_MODEL in the project .env before starting analysis.")
        if c.LLM_PROVIDER == "local" and not c.LLM_BASE_URL:
            raise ModelError("Set LLM_BASE_URL to your local OpenAI-compatible /v1 endpoint.")
        if not c.LLM_MODEL:
            raise ModelError("LLM_MODEL is required.")

    async def complete(self, system: str, messages: list[dict]) -> dict:
        self.validate_config()
        c = self.config
        if c.LLM_PROVIDER == "gemini":
            base = c.LLM_BASE_URL or "https://generativelanguage.googleapis.com/v1beta"
            url = f"{base.rstrip('/')}/models/{c.LLM_MODEL}:generateContent"
            headers = {"x-goog-api-key": c.LLM_API_KEY}
            body = {"systemInstruction": {"parts": [{"text": system}]},
                    "contents": [{"role": "model" if m["role"] == "assistant" else "user",
                                  "parts": [{"text": m["content"]}]} for m in messages],
                    "generationConfig": {"responseMimeType": "application/json", "maxOutputTokens": 8192}}
        elif c.LLM_PROVIDER == "claude":
            url = f"{(c.LLM_BASE_URL or 'https://api.anthropic.com/v1').rstrip('/')}/messages"
            headers = {"x-api-key": c.LLM_API_KEY, "anthropic-version": "2023-06-01"}
            body = {"model": c.LLM_MODEL, "system": system, "messages": messages, "max_tokens": 8192}
        else:
            url = f"{(c.LLM_BASE_URL or 'https://api.openai.com/v1').rstrip('/')}/chat/completions"
            headers = {"Authorization": f"Bearer {c.LLM_API_KEY or 'local'}"}
            body = {"model": c.LLM_MODEL, "messages": [{"role": "system", "content": system}, *messages],
                    "response_format": {"type": "json_object"}}
            body["max_tokens" if c.LLM_PROVIDER == "local" else "max_completion_tokens"] = 8192
        for attempt in range(c.LLM_MAX_RETRIES + 1):
            try:
                async with self.semaphore:
                    async with httpx.AsyncClient(timeout=c.LLM_TIMEOUT_SECONDS, transport=self.transport) as client:
                        response = await client.post(url, headers=headers, json=body)
                if response.status_code == 429 or response.status_code >= 500:
                    if attempt < c.LLM_MAX_RETRIES:
                        await asyncio.sleep(min(2 ** attempt, 8))
                        continue
                if response.status_code >= 400:
                    raise ModelError(f"{c.LLM_PROVIDER} returned HTTP {response.status_code}. Check model access, credentials, and quota.")
                data = response.json()
                if c.LLM_PROVIDER == "gemini":
                    content = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"] if not p.get("thought"))
                elif c.LLM_PROVIDER == "claude":
                    content = "".join(p.get("text", "") for p in data["content"] if p.get("type") == "text")
                else:
                    content = data["choices"][0]["message"]["content"]
                result = json.loads(content)
                if not isinstance(result, dict):
                    raise ValueError("Expected an object")
                return result
            except (httpx.TransportError, KeyError, IndexError, ValueError, TypeError):
                if attempt == c.LLM_MAX_RETRIES:
                    raise ModelError("Model request timed out, failed to connect, or returned invalid JSON.") from None
                await asyncio.sleep(min(2 ** attempt, 8))
        raise ModelError("Model retry budget exhausted.")
