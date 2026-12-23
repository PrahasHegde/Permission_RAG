"""Model adapters. All models are open-weight:

* Ollama (local)                         -- embeddings always; LLM by default
* Any OpenAI-compatible host of open models (Groq, OpenRouter, Together, vLLM, ...)
  -- optional hosted LLM, e.g. Groq's free tier serving Llama 3.3 70B.

Embeddings stay local even when the LLM is hosted. Note what leaves the machine with
a hosted LLM: only the prompt, i.e. the question plus chunks the user is already
authorized to read. Unauthorized chunks never reach any model.
"""
from __future__ import annotations

import json
import logging
import re
import time
from typing import Any, Iterable, Iterator, Protocol

import httpx
import ollama

log = logging.getLogger("prag.llm")


class LLMError(RuntimeError):
    """A model call failed in a way worth showing the user verbatim."""


class Embedder(Protocol):
    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...
    def embed_query(self, text: str) -> list[float]: ...


class LLM(Protocol):
    model: str
    provider: str
    hosted: bool

    def generate(self, messages: list[dict[str, str]]) -> str: ...
    def stream(self, messages: list[dict[str, str]]) -> Iterator[str]: ...
    def health(self) -> dict[str, Any]: ...


# --- Ollama (local) -----------------------------------------------------------

def _ollama_models(client: ollama.Client) -> set[str]:
    return {m.model for m in client.list().models}


def _has(models: set[str], name: str) -> bool:
    return name in models or f"{name}:latest" in models


class OllamaEmbedder:
    provider = "ollama"

    def __init__(self, model: str, host: str, batch_size: int = 32):
        self.model = model
        self.client = ollama.Client(host=host)
        self.batch_size = batch_size
        # nomic-embed-text is trained with task prefixes
        self._doc_prefix, self._query_prefix = ("search_document: ", "search_query: ") if "nomic" in model else ("", "")

    def _embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        try:
            for i in range(0, len(texts), self.batch_size):
                out.extend(self.client.embed(model=self.model, input=texts[i : i + self.batch_size])["embeddings"])
        except (httpx.ConnectError, ConnectionError) as e:
            raise LLMError("Ollama is not running (needed for embeddings). Open the Ollama app and retry.") from e
        return out

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._embed([self._doc_prefix + t for t in texts])

    def embed_query(self, text: str) -> list[float]:
        return self._embed([self._query_prefix + text])[0]

    def health(self) -> dict[str, Any]:
        try:
            ok = _has(_ollama_models(self.client), self.model)
            return {"provider": "ollama", "model": self.model, "ok": ok,
                    "detail": None if ok else f"model missing: run `ollama pull {self.model}`"}
        except Exception as e:  # noqa: BLE001
            return {"provider": "ollama", "model": self.model, "ok": False,
                    "detail": f"Ollama not reachable ({type(e).__name__}). Open the Ollama app."}


class OllamaLLM:
    provider = "ollama"
    hosted = False

    def __init__(self, model: str, host: str, temperature: float = 0.1):
        self.model = model
        self.client = ollama.Client(host=host)
        self.temperature = temperature

    def generate(self, messages: list[dict[str, str]]) -> str:
        try:
            resp = self.client.chat(model=self.model, messages=messages, options={"temperature": self.temperature})
        except (httpx.ConnectError, ConnectionError) as e:
            raise LLMError("Ollama is not running. Open the Ollama app and retry.") from e
        except ollama.ResponseError as e:
            raise LLMError(f"Ollama error: {e.error}") from e
        return _strip_reasoning(resp["message"]["content"])

    def stream(self, messages: list[dict[str, str]]) -> Iterator[str]:
        def parts() -> Iterator[str]:
            for part in self.client.chat(model=self.model, messages=messages, stream=True,
                                         options={"temperature": self.temperature}):
                yield part["message"]["content"] or ""
        try:
            yield from _strip_reasoning_stream(parts())
        except (httpx.TransportError, ConnectionError) as e:
            raise LLMError("Lost the connection to Ollama. Check that the Ollama app is running and retry.") from e
        except ollama.ResponseError as e:
            raise LLMError(f"Ollama error: {e.error}") from e

    def health(self) -> dict[str, Any]:
        try:
            ok = _has(_ollama_models(self.client), self.model)
            return {"provider": self.provider, "model": self.model, "hosted": False, "ok": ok,
                    "detail": None if ok else f"model missing: run `ollama pull {self.model}`"}
        except Exception as e:  # noqa: BLE001
            return {"provider": self.provider, "model": self.model, "hosted": False, "ok": False,
                    "detail": f"Ollama not reachable ({type(e).__name__}). Open the Ollama app."}


# --- OpenAI-compatible hosts of open models -----------------------------------

class OpenAICompatLLM:
    hosted = True

    def __init__(self, provider: str, base_url: str, api_key: str, model: str,
                 temperature: float = 0.1, timeout: float = 60.0, max_retries: int = 2,
                 fallback_models: list[str] | None = None):
        self.provider = provider
        self.fallback_models = list(fallback_models or [])  # empty = model is pinned by the user
        self._model_checked = not self.fallback_models
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.temperature = temperature
        self.max_retries = max_retries
        self._http = httpx.Client(timeout=timeout, headers={
            "Authorization": f"Bearer {api_key}",
            "X-Title": "permission-aware-rag",  # OpenRouter app attribution (ignored elsewhere)
        })
        self._health_cache: tuple[float, dict[str, Any]] | None = None

    def _available_models(self) -> set[str]:
        r = self._http.get(f"{self.base_url}/models", timeout=10)
        if r.status_code == 401:
            raise LLMError(f"{self.provider} rejected the API key (401). Check the API key in .env.")
        r.raise_for_status()
        return {m.get("id") for m in r.json().get("data", [])}

    def _ensure_model(self) -> None:
        """If the default model was retired by the host, switch to the first available candidate."""
        if self._model_checked:
            return
        try:
            ids = self._available_models()
        except httpx.HTTPError:
            return  # can't tell; try the configured model and let the call report errors
        if self.model not in ids:
            pick = next((m for m in self.fallback_models if m in ids), None)
            if pick:
                log.warning("%s: model %s unavailable, using %s", self.provider, self.model, pick)
                self.model = pick
        self._model_checked = True

    def generate(self, messages: list[dict[str, str]]) -> str:
        r = self._send(messages, stream=False)
        return _strip_reasoning(r.json()["choices"][0]["message"]["content"] or "")

    def stream(self, messages: list[dict[str, str]]) -> Iterator[str]:
        r = self._send(messages, stream=True)
        try:
            yield from _strip_reasoning_stream(self._deltas(r))
        except httpx.HTTPError as e:
            raise LLMError(f"Lost the connection to {self.provider} mid-answer ({type(e).__name__}).") from e
        finally:
            r.close()  # also stops generation when the user cancels

    def _deltas(self, r: httpx.Response) -> Iterator[str]:
        for line in r.iter_lines():
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                return
            event = json.loads(data)
            if event.get("error"):
                raise LLMError(f"{self.provider} error: {_error_message(event)}")
            for choice in event.get("choices", []):
                yield choice.get("delta", {}).get("content") or ""

    def _send(self, messages: list[dict[str, str]], stream: bool) -> httpx.Response:
        """POST with retries. With stream=True the caller must close the returned response."""
        self._ensure_model()
        body = {"model": self.model, "messages": messages, "temperature": self.temperature}
        if stream:
            body["stream"] = True
        for attempt in range(self.max_retries + 1):
            try:
                req = self._http.build_request("POST", f"{self.base_url}/chat/completions", json=body)
                r = self._http.send(req, stream=stream)
                if r.status_code >= 400:
                    r.read()
                    r.close()
            except httpx.HTTPError as e:
                raise LLMError(f"Could not reach {self.provider} ({type(e).__name__}). Check your internet connection.") from e
            if r.status_code == 429 or r.status_code >= 500:
                wait = _retry_after(r)
                if attempt < self.max_retries and wait <= 20:
                    time.sleep(wait)
                    continue
                if r.status_code == 429:
                    raise LLMError(f"{self.provider} free-tier rate limit reached; try again in ~{int(wait)}s.")
                raise LLMError(f"{self.provider} server error {r.status_code}; try again shortly.")
            if r.status_code == 401:
                raise LLMError(f"{self.provider} rejected the API key (401). Check the API key in .env.")
            if r.status_code >= 400:
                raise LLMError(f"{self.provider} error {r.status_code}: {_error_text(r)}")
            return r
        raise LLMError(f"{self.provider}: retries exhausted")

    def health(self) -> dict[str, Any]:
        now = time.monotonic()
        if self._health_cache and now - self._health_cache[0] < 60:
            return self._health_cache[1]
        info: dict[str, Any] = {"provider": self.provider, "model": self.model, "hosted": True, "ok": False, "detail": None}
        try:
            self._model_checked = False if self.fallback_models else True
            self._ensure_model()
            ids = self._available_models()
            info["model"] = self.model
            info["ok"] = self.model in ids
            if not info["ok"]:
                info["detail"] = f"model '{self.model}' not offered by {self.provider}; set LLM_MODEL in .env"
        except LLMError as e:
            info["detail"] = str(e)
        except httpx.HTTPError as e:
            info["detail"] = f"{self.provider} unreachable ({type(e).__name__})"
        self._health_cache = (now, info)
        return info


def _strip_reasoning(text: str) -> str:
    """Some open reasoning models (e.g. Qwen3) may emit <think>...</think> before the answer."""
    return re.sub(r"<think>.*?</think>\s*", "", text, flags=re.DOTALL).strip()


def _strip_reasoning_stream(parts: Iterable[str]) -> Iterator[str]:
    """_strip_reasoning for a stream, where a tag may be split across parts."""
    open_tag, close_tag = "<think>", "</think>"
    buf, thinking, started = "", False, False
    for part in parts:
        buf += part
        out = ""
        while True:
            if thinking:
                end = buf.find(close_tag)
                if end < 0:
                    buf = buf[-len(close_tag):]
                    break
                buf, thinking = buf[end + len(close_tag):], False
            elif (start := buf.find(open_tag)) >= 0:
                out += buf[:start]
                buf, thinking = buf[start + len(open_tag):], True
            else:  # hold back a tail that could be the start of a tag
                held = next((n for n in range(min(len(buf), len(open_tag) - 1), 0, -1) if open_tag.startswith(buf[-n:])), 0)
                out += buf[:len(buf) - held]
                buf = buf[len(buf) - held:]
                break
        if not started:
            out = out.lstrip()
        if out:
            started = True
            yield out
    if buf and not thinking:
        yield buf


def _retry_after(r: httpx.Response) -> float:
    try:
        return max(1.0, float(r.headers.get("retry-after", "2")))
    except ValueError:
        return 2.0


def _error_text(r: httpx.Response) -> str:
    try:
        return _error_message(r.json())
    except Exception:  # noqa: BLE001
        return r.text[:200]


def _error_message(body: dict[str, Any]) -> str:
    err = body.get("error", {})
    return err.get("message", str(err)) if isinstance(err, dict) else str(err)
