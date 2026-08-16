from __future__ import annotations

import time
import uuid

import httpx

from llm.base import LLMError
from llm.io_log import log_error, log_request, log_response
from settings import settings

OAUTH_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
API_URL = "https://gigachat.devices.sberbank.ru/api/v1/chat/completions"


class GigaChatProvider:
    api_key_name = "gigachat"

    _token: str | None = None
    _token_expires: float = 0.0

    def __init__(self, model_id: str) -> None:
        self.model_id = model_id
        self.auth_key = settings.api_keys.get(self.api_key_name, "")

    async def _ensure_token(self) -> str:
        now = time.time()
        if GigaChatProvider._token and now < GigaChatProvider._token_expires - 60:
            return GigaChatProvider._token

        headers = {
            "Authorization": f"Basic {self.auth_key}",
            "RqUID": str(uuid.uuid4()),
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
        }
        async with httpx.AsyncClient(timeout=30, verify=False) as client:
            r = await client.post(
                OAUTH_URL, headers=headers, data={"scope": "GIGACHAT_API_PERS"}
            )
            if r.status_code != 200:
                raise LLMError(f"GigaChat oauth {r.status_code}: {r.text[:300]}")
            data = r.json()

        GigaChatProvider._token = data["access_token"]
        GigaChatProvider._token_expires = data.get("expires_at", 0) / 1000 or time.time() + 1500
        return GigaChatProvider._token

    async def complete(
        self, system: str, messages: list[dict], max_tokens: int, temperature: float
    ) -> str:
        token = await self._ensure_token()
        payload = {
            "model": self.model_id,
            "messages": [{"role": "system", "content": system}] + messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }
        call_id = log_request("GigaChatProvider", self.model_id, payload)
        async with httpx.AsyncClient(
            timeout=settings.llm.request_timeout_sec, verify=False
        ) as client:
            r = await client.post(API_URL, headers=headers, json=payload)
            log_response(call_id, "GigaChatProvider", r.status_code, r.text)
            if r.status_code == 401:
                GigaChatProvider._token = None
                err = "GigaChat token expired"
                log_error(call_id, "GigaChatProvider", err)
                raise LLMError(err)
            if r.status_code != 200:
                err = f"GigaChat {r.status_code}: {r.text[:300]}"
                log_error(call_id, "GigaChatProvider", err)
                raise LLMError(err)
            data = r.json()

        try:
            return data["choices"][0]["message"]["content"]
        except (KeyError, IndexError) as exc:
            err = f"Malformed GigaChat response: {data}"
            log_error(call_id, "GigaChatProvider", err)
            raise LLMError(err) from exc
