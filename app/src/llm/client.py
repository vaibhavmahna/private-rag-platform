"""Unified async client for Ollama (CPU) and vLLM / OpenAI-compatible (GPU) servers."""

from __future__ import annotations

from typing import Protocol

import httpx

from src.config import Settings


class ModelBackendError(RuntimeError):
    """Raised when an internal LLM or embedding server returns an error."""


class ModelClientProtocol(Protocol):
    """Protocol implemented by ModelClient (and test doubles)."""

    async def embed(self, texts: list[str]) -> list[list[float]]: ...

    async def generate(self, system_prompt: str, user_prompt: str) -> str: ...

    async def health_check(self) -> bool: ...


class ModelClient:
    """Async HTTP client talking exclusively to internal cluster/local model endpoints."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def _auth_headers(self, api_key: str) -> dict[str, str]:
        if api_key:
            return {"Authorization": f"Bearer {api_key}"}
        return {}

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []

        try:
            if self._settings.model_backend == "ollama":
                return await self._embed_ollama(texts)
            return await self._embed_openai_compatible(texts)
        except httpx.HTTPError as exc:
            raise ModelBackendError(f"Embedding backend request failed: {exc}") from exc

    async def _embed_ollama(self, texts: list[str]) -> list[list[float]]:
        base = self._settings.embed_base_url.rstrip("/")
        async with httpx.AsyncClient(timeout=self._settings.embed_timeout_seconds) as client:
            resp = await client.post(
                f"{base}/api/embed",
                json={"model": self._settings.embed_model, "input": texts},
            )
            if resp.status_code == 404:
                # Fallback for older Ollama versions supporting only /api/embeddings
                vectors: list[list[float]] = []
                for item in texts:
                    single = await client.post(
                        f"{base}/api/embeddings",
                        json={"model": self._settings.embed_model, "prompt": item},
                    )
                    if single.status_code >= 400:
                        raise ModelBackendError(
                            f"Ollama embeddings error ({single.status_code}): {single.text}"
                        )
                    vectors.append(single.json()["embedding"])
                return vectors

            if resp.status_code >= 400:
                raise ModelBackendError(
                    f"Ollama embed error ({resp.status_code}): {resp.text}"
                )
            data = resp.json()
            embeddings = data.get("embeddings")
            if not isinstance(embeddings, list) or len(embeddings) != len(texts):
                raise ModelBackendError("Unexpected embedding response shape from Ollama.")
            return embeddings

    async def _embed_openai_compatible(self, texts: list[str]) -> list[list[float]]:
        base = self._settings.embed_base_url.rstrip("/")
        headers = self._auth_headers(self._settings.embed_api_key)
        async with httpx.AsyncClient(timeout=self._settings.embed_timeout_seconds) as client:
            resp = await client.post(
                f"{base}/v1/embeddings",
                headers=headers,
                json={"model": self._settings.embed_model, "input": texts},
            )
            if resp.status_code >= 400:
                raise ModelBackendError(
                    f"vLLM/OpenAI embeddings error ({resp.status_code}): {resp.text}"
                )
            data = resp.json()
            items = sorted(data.get("data", []), key=lambda item: item.get("index", 0))
            if len(items) != len(texts):
                raise ModelBackendError("Unexpected embedding count from vLLM backend.")
            return [item["embedding"] for item in items]

    async def generate(self, system_prompt: str, user_prompt: str) -> str:
        try:
            if self._settings.model_backend == "ollama":
                return await self._generate_ollama(system_prompt, user_prompt)
            return await self._generate_openai_compatible(system_prompt, user_prompt)
        except httpx.HTTPError as exc:
            raise ModelBackendError(f"LLM backend request failed: {exc}") from exc

    async def _generate_ollama(self, system_prompt: str, user_prompt: str) -> str:
        base = self._settings.llm_base_url.rstrip("/")
        payload = {
            "model": self._settings.llm_model,
            "stream": False,
            "options": {
                "temperature": self._settings.llm_temperature,
                "num_predict": self._settings.llm_max_tokens,
            },
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        async with httpx.AsyncClient(timeout=self._settings.llm_timeout_seconds) as client:
            resp = await client.post(f"{base}/api/chat", json=payload)
            if resp.status_code >= 400:
                raise ModelBackendError(f"Ollama chat error ({resp.status_code}): {resp.text}")
            data = resp.json()
            content = data.get("message", {}).get("content", "")
            return str(content).strip()

    async def _generate_openai_compatible(self, system_prompt: str, user_prompt: str) -> str:
        base = self._settings.llm_base_url.rstrip("/")
        headers = self._auth_headers(self._settings.llm_api_key)
        payload = {
            "model": self._settings.llm_model,
            "temperature": self._settings.llm_temperature,
            "max_tokens": self._settings.llm_max_tokens,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        async with httpx.AsyncClient(timeout=self._settings.llm_timeout_seconds) as client:
            resp = await client.post(
                f"{base}/v1/chat/completions",
                headers=headers,
                json=payload,
            )
            if resp.status_code >= 400:
                raise ModelBackendError(f"vLLM chat error ({resp.status_code}): {resp.text}")
            data = resp.json()
            choices = data.get("choices", [])
            if not choices:
                raise ModelBackendError("No completion choices returned by vLLM.")
            return str(choices[0].get("message", {}).get("content", "")).strip()

    async def health_check(self) -> bool:
        base = self._settings.llm_base_url.rstrip("/")
        url = f"{base}/api/tags" if self._settings.model_backend == "ollama" else f"{base}/health"
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.get(url)
                return resp.status_code < 400
        except Exception:
            return False
