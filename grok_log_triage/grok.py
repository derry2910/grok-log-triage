"""Minimal client for the Grok inference API (OpenAI-compatible, stdlib only).

Docs: https://docs.grok.com/developers/rest-api-reference/inference
Base URL: https://api.x.ai  ·  Auth: `Authorization: Bearer <API key>`
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

DEFAULT_BASE_URL = "https://api.x.ai"
DEFAULT_MODEL = "grok-4.7"
DEFAULT_TIMEOUT = 120

_FENCE_RE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL)


class GrokError(RuntimeError):
    """Anything that stops us getting a usable answer out of the API."""


def _normalise_base(url: str) -> str:
    """Accept both `https://api.x.ai` and `https://relay.example/v1`.

    Gateways disagree about whether the version segment belongs in the base URL,
    so we strip it and rebuild `/v1/...` ourselves.
    """
    cleaned = url.strip().rstrip("/")
    if cleaned.endswith("/v1"):
        cleaned = cleaned[: -len("/v1")]
    return cleaned


@dataclass
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


@dataclass
class Completion:
    text: str
    usage: Usage
    latency_s: float
    model: str


class GrokClient:
    def __init__(
        self,
        api_key: str | None = None,
        model: str = DEFAULT_MODEL,
        base_url: str = DEFAULT_BASE_URL,
        timeout: int = DEFAULT_TIMEOUT,
        retries: int = 2,
        headers: dict[str, str] | None = None,
    ) -> None:
        key = api_key or os.environ.get("XAI_API_KEY", "").strip()
        if not key:
            raise GrokError(
                "no API key: set XAI_API_KEY (https://console.x.ai) or pass --api-key"
            )
        self._key = key
        self.model = model
        self.base_url = _normalise_base(base_url)
        self.timeout = timeout
        self.retries = retries
        # Extra or replacement headers, for gateways that want `x-api-key`,
        # a channel id, or anything else that is not `Authorization: Bearer`.
        self._extra_headers = dict(headers or {})

    # ------------------------------------------------------------------ public
    def _chat_url(self) -> str:
        # A full endpoint was supplied: use it verbatim.
        if self.base_url.endswith("/chat/completions"):
            return self.base_url
        return f"{self.base_url}/v1/chat/completions"

    def _models_url(self) -> str:
        if self.base_url.endswith("/chat/completions"):
            return self.base_url[: -len("/chat/completions")] + "/models"
        return f"{self.base_url}/v1/models"

    def _headers(self, with_body: bool) -> dict[str, str]:
        headers = {"Authorization": f"Bearer {self._key}", "Accept": "application/json"}
        if with_body:
            headers["Content-Type"] = "application/json"
        headers.update(self._extra_headers)
        return headers

    def list_models(self) -> list[str]:
        """Probe `/v1/models`. Useful to check a relay endpoint before a real run."""
        request = urllib.request.Request(self._models_url(), headers=self._headers(False))
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                data = json.loads(response.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
            raise GrokError(f"HTTP {exc.code} on /v1/models: {detail}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise GrokError(f"network error on /v1/models: {exc}") from exc
        entries = data.get("data")
        if not isinstance(entries, list):
            raise GrokError(f"unexpected /v1/models payload: {str(data)[:200]}")
        return [str(m["id"]) for m in entries if isinstance(m, dict) and m.get("id")]

    def complete(self, system: str, user: str, json_mode: bool = True) -> Completion:
        payload: dict = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0.1,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        body = json.dumps(payload).encode("utf-8")
        started = time.monotonic()
        last: Exception | None = None

        for attempt in range(self.retries + 1):
            request = urllib.request.Request(
                self._chat_url(),
                data=body,
                headers=self._headers(True),
                method="POST",
            )
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    raw = response.read().decode("utf-8", "replace")
                return _decode(raw, self.model, time.monotonic() - started)
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", "replace")[:400]
                last = GrokError(f"HTTP {exc.code}: {detail}")
                if json_mode and exc.code == 400 and "response_format" in detail.lower():
                    # Some OpenAI-compatible gateways (relays, self-hosted proxies)
                    # do not implement response_format. Drop it and rely on the
                    # prompt instead -- parse_json_payload tolerates the noise.
                    payload.pop("response_format", None)
                    json_mode = False
                    body = json.dumps(payload).encode("utf-8")
                    if attempt < self.retries:
                        continue
                if exc.code not in (429, 500, 502, 503, 504) or attempt == self.retries:
                    raise last from exc
                time.sleep(2 ** attempt)
            except (urllib.error.URLError, TimeoutError) as exc:
                last = GrokError(f"network error: {exc}")
                if attempt == self.retries:
                    raise last from exc
                time.sleep(2 ** attempt)

        raise last or GrokError("unknown failure")


def _decode(raw: str, model: str, latency: float) -> Completion:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise GrokError(f"response was not JSON: {raw[:200]}") from exc

    choices = data.get("choices") or []
    if not choices:
        raise GrokError(f"no choices in response: {raw[:200]}")

    message = choices[0].get("message") or {}
    text = (message.get("content") or "").strip()
    if not text:
        raise GrokError("empty completion")

    usage = data.get("usage") or {}
    return Completion(
        text=text,
        usage=Usage(
            prompt_tokens=int(usage.get("prompt_tokens") or 0),
            completion_tokens=int(usage.get("completion_tokens") or 0),
        ),
        latency_s=latency,
        model=data.get("model") or model,
    )


def parse_json_payload(text: str) -> dict:
    """Accept a bare object, a fenced block, or an object embedded in prose."""
    candidate = text.strip()
    fenced = _FENCE_RE.match(candidate)
    if fenced:
        candidate = fenced.group(1).strip()
    try:
        return json.loads(candidate)
    except json.JSONDecodeError:
        pass
    start, end = candidate.find("{"), candidate.rfind("}")
    if start != -1 and end > start:
        try:
            return json.loads(candidate[start : end + 1])
        except json.JSONDecodeError:
            pass
    raise GrokError("model reply did not contain a JSON object")
