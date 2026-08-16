from __future__ import annotations

import httpx

from llm.base import LLMError
from settings import settings


class OpenAICompatProvider:
    base_url: str = ""
    api_key_name: str = ""

    def __init__(self, model_id: str) -> None:
        self.model_id = model_id
        self.api_key = settings.api_keys.get(self.api_key_name, "")

    def _headers(self) -> dict:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    async def complete(
        self, system: str, messages: list[dict], max_tokens: int, temperature: float
    ) -> str:
        payload = {
            "model": self.model_id,
            "messages": [{"role": "system", "content": system}] + messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        async with httpx.AsyncClient(timeout=settings.llm.request_timeout_sec) as client:
            r = await client.post(
                f"{self.base_url}/chat/completions",
                headers=self._headers(),
                json=payload,
            )
            if r.status_code != 200:
                raise LLMError(f"{self.__class__.__name__} {r.status_code}: {r.text[:300]}")
            data = r.json()
            try:
                return data["choices"][0]["message"]["content"]
            except (KeyError, IndexError) as exc:
                raise LLMError(f"Malformed response: {data}") from exc


class GroqProvider(OpenAICompatProvider):
    base_url = "https://api.groq.com/openai/v1"
    api_key_name = "groq"

    _next_key_index = 0

    def __init__(self, model_id: str) -> None:
        self.model_id = model_id
        self.keys = settings.groq_api_keys or [settings.api_keys.get("groq", "")]
        self.api_key = self.keys[GroqProvider._next_key_index % len(self.keys)]

    async def complete(
        self, system: str, messages: list[dict], max_tokens: int, temperature: float
    ) -> str:
        last_error: Exception | None = None
        for attempt in range(len(self.keys)):
            key_index = (GroqProvider._next_key_index + attempt) % len(self.keys)
            self.api_key = self.keys[key_index]
            payload = {
                "model": self.model_id,
                "messages": [{"role": "system", "content": system}] + messages,
                "max_tokens": max_tokens,
                "temperature": temperature,
            }
            async with httpx.AsyncClient(timeout=settings.llm.request_timeout_sec) as client:
                r = await client.post(
                    f"{self.base_url}/chat/completions",
                    headers=self._headers(),
                    json=payload,
                )
            if r.status_code in (401, 429):
                last_error = LLMError(
                    f"{self.__class__.__name__} {r.status_code}: {r.text[:300]}"
                )
                continue
            if r.status_code != 200:
                raise LLMError(f"{self.__class__.__name__} {r.status_code}: {r.text[:300]}")
            GroqProvider._next_key_index = key_index
            data = r.json()
            try:
                return data["choices"][0]["message"]["content"]
            except (KeyError, IndexError) as exc:
                raise LLMError(f"Malformed response: {data}") from exc

        GroqProvider._next_key_index = (GroqProvider._next_key_index + 1) % len(self.keys)
        raise last_error or LLMError("All Groq API keys exhausted")


class OpenRouterProvider(OpenAICompatProvider):
    base_url = "https://openrouter.ai/api/v1"
    api_key_name = "openrouter"


class GoogleProvider:
    api_key_name = "google"

    def __init__(self, model_id: str) -> None:
        self.model_id = model_id
        self.api_key = settings.api_keys.get(self.api_key_name, "")

    async def complete(
        self, system: str, messages: list[dict], max_tokens: int, temperature: float
    ) -> str:
        contents = []
        for m in messages:
            role = "user" if m["role"] == "user" else "model"
            contents.append({"role": role, "parts": [{"text": m["content"]}]})

        payload = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": contents,
            "generationConfig": {
                "maxOutputTokens": max_tokens,
                "temperature": temperature,
            },
        }
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.model_id}:generateContent"
        )
        async with httpx.AsyncClient(timeout=settings.llm.request_timeout_sec) as client:
            r = await client.post(
                url, headers={"x-goog-api-key": self.api_key}, json=payload
            )
            if r.status_code != 200:
                raise LLMError(f"Google {r.status_code}: {r.text[:300]}")
            data = r.json()
            try:
                return data["candidates"][0]["content"]["parts"][0]["text"]
            except (KeyError, IndexError) as exc:
                raise LLMError(f"Malformed response: {data}") from exc


from llm.providers.gigachat import GigaChatProvider

PROVIDER_MAP = {
    "groq": GroqProvider,
    "openrouter": OpenRouterProvider,
    "google": GoogleProvider,
    "gigachat": GigaChatProvider,
}


def get_provider(model_key: str):
    spec = settings.models.get(model_key)
    if spec is None:
        raise LLMError(f"Unknown model key: {model_key}")
    cls = PROVIDER_MAP.get(spec.provider)
    if cls is None:
        raise LLMError(f"Unsupported provider: {spec.provider}")
    return cls(spec.model_id)
