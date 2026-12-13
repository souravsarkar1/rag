from collections.abc import AsyncGenerator

import httpx
import structlog
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from app.core.config import get_settings
from app.core.exceptions import OllamaError

settings = get_settings()
logger = structlog.get_logger()

_shared_clients: dict[str, httpx.AsyncClient] = {}


def _get_shared_client(base_url: str) -> httpx.AsyncClient:
    client = _shared_clients.get(base_url)
    if client is None or client.is_closed:
        client = httpx.AsyncClient(
            base_url=base_url,
            timeout=httpx.Timeout(120.0, connect=10.0),
            limits=httpx.Limits(max_connections=50, max_keepalive_connections=20),
        )
        _shared_clients[base_url] = client
    return client


class OllamaService:
    def __init__(self, base_url: str | None = None):
        self.base_url = base_url or settings.ollama_base_url
        self.llm_model = settings.ollama_llm_model
        self.embedding_model = settings.ollama_embedding_model
        self.keep_alive = settings.ollama_keep_alive
        self._client: httpx.AsyncClient | None = None

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is not None and not self._client.is_closed:
            return self._client
        return _get_shared_client(self.base_url)

    async def close(self) -> None:
        if self._client and not self._client.is_closed:
            await self._client.aclose()
            self._client = None

    @classmethod
    async def close_all(cls) -> None:
        for client in list(_shared_clients.values()):
            if not client.is_closed:
                await client.aclose()
        _shared_clients.clear()

    @retry(
        wait=wait_exponential(multiplier=1, min=1, max=10),
        stop=stop_after_attempt(3),
        retry=retry_if_exception_type((httpx.TimeoutException, httpx.ConnectError)),
    )
    async def generate_embedding(self, text: str) -> list[float]:
        embeddings = await self.generate_embeddings_batch([text])
        return embeddings[0]

    @retry(
        wait=wait_exponential(multiplier=1, min=1, max=10),
        stop=stop_after_attempt(3),
        retry=retry_if_exception_type((httpx.TimeoutException, httpx.ConnectError)),
    )
    async def generate_embeddings_batch(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []

        response = await self.client.post(
            "/api/embed",
            json={
                "model": self.embedding_model,
                "input": texts,
                "keep_alive": self.keep_alive,
            },
        )
        if response.status_code == 404:
            return await self._generate_embeddings_legacy(texts)

        response.raise_for_status()
        data = response.json()
        embeddings: list[list[float]] = data.get("embeddings", [])
        if len(embeddings) != len(texts):
            raise OllamaError(
                f"Expected {len(texts)} embeddings, got {len(embeddings)}",
                {"model": self.embedding_model},
            )
        for embedding in embeddings:
            if len(embedding) != 768:
                raise OllamaError(
                    f"Unexpected embedding dimension: {len(embedding)}, expected 768",
                    {"model": self.embedding_model, "dimension": len(embedding)},
                )
        return embeddings

    async def _generate_embeddings_legacy(self, texts: list[str]) -> list[list[float]]:
        embeddings = []
        for text in texts:
            response = await self.client.post(
                "/api/embeddings",
                json={
                    "model": self.embedding_model,
                    "prompt": text,
                    "keep_alive": self.keep_alive,
                },
            )
            response.raise_for_status()
            data = response.json()
            embedding: list[float] = data.get("embedding", [])
            if len(embedding) != 768:
                raise OllamaError(
                    f"Unexpected embedding dimension: {len(embedding)}, expected 768",
                    {"model": self.embedding_model, "dimension": len(embedding)},
                )
            embeddings.append(embedding)
        return embeddings

    @retry(
        wait=wait_exponential(multiplier=1, min=1, max=10),
        stop=stop_after_attempt(3),
        retry=retry_if_exception_type((httpx.TimeoutException, httpx.ConnectError)),
    )
    async def chat_completion(
        self,
        messages: list[dict],
        model: str | None = None,
        temperature: float = 0.2,
        num_predict: int = 1024,
    ) -> str:
        model = model or self.llm_model
        payload = {
            "model": model,
            "messages": messages,
            "stream": False,
            "keep_alive": self.keep_alive,
            "options": {
                "temperature": temperature,
                "num_ctx": 4096,
                "num_predict": num_predict,
            },
        }

        response = await self.client.post("/api/chat", json=payload)
        response.raise_for_status()
        data = response.json()
        content: str = data.get("message", {}).get("content", "")
        return content

    async def warmup(self) -> None:
        try:
            await self.client.post(
                "/api/embed",
                json={
                    "model": self.embedding_model,
                    "input": ["warmup"],
                    "keep_alive": self.keep_alive,
                },
            )
            await self.client.post(
                "/api/generate",
                json={
                    "model": self.llm_model,
                    "prompt": "",
                    "keep_alive": self.keep_alive,
                },
            )
        except Exception as e:
            logger.debug("ollama_warmup_skipped", error=str(e))

    @retry(
        wait=wait_exponential(multiplier=1, min=1, max=10),
        stop=stop_after_attempt(3),
        retry=retry_if_exception_type((httpx.TimeoutException, httpx.ConnectError)),
    )
    async def chat_completion_stream(
        self,
        messages: list[dict],
        model: str | None = None,
        temperature: float = 0.1,
    ) -> AsyncGenerator[str, None]:
        model = model or self.llm_model
        payload = {
            "model": model,
            "messages": messages,
            "stream": True,
            "options": {"temperature": temperature},
        }
        return self._stream_chat(payload)

    async def _stream_chat(self, payload: dict) -> AsyncGenerator[str, None]:
        async with self.client.stream("POST", "/api/chat", json=payload) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if line:
                    import json
                    data = json.loads(line)
                    if "message" in data and "content" in data["message"]:
                        yield data["message"]["content"]

    async def check_model_availability(self, model: str | None = None) -> bool:
        model = model or self.llm_model
        try:
            response = await self.client.get("/api/tags")
            response.raise_for_status()
            data = response.json()
            models = [m["name"] for m in data.get("models", [])]
            return model in models
        except Exception:
            return False

    async def health_check(self) -> bool:
        try:
            response = await self.client.get("/api/tags")
            return response.status_code == 200
        except Exception:
            return False
