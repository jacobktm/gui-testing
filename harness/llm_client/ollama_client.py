"""Ollama provider client (native /api/chat via the ollama SDK).

Only the wire format lives in this file. The reply budget, the pacing queue,
the retry escalation and the wording of a failed request are shared policy in
``.base``, so this provider cannot behave differently from any other - see the
``DEFAULT_TIMEOUT`` note there for why the budget is deliberately generous.
"""

from __future__ import annotations

from ollama import Client

from ..config import ollama_config
from .base import LlmClient

__all__ = ["OllamaClient"]


class OllamaClient(LlmClient):
    provider_name = "Ollama"

    def __init__(self):
        super().__init__()
        ollama_conf = ollama_config()
        self.ip = ollama_conf.get("REMOTE_OLLAMA_IP", None)
        self.port = ollama_conf.get("REMOTE_OLLAMA_PORT", None)
        self.model = ollama_conf.get("model", None)
        self.options = {"num_ctx": 32768}
        # The SDK fixes the timeout per client, so a request that wants a
        # different budget (see retry_options) needs its own handle.
        self._handles: dict[float, Client] = {}

    def connect(self):
        if self.client:
            return
        if not self.ip or not self.port:
            print("ERROR: No IP or port.", flush=True)
            return
        self.client = Client(host=f"http://{self.ip}:{self.port}",
                             timeout=self.timeout)

    def _handle(self, timeout: float) -> Client:
        """SDK handle for one reply budget; only the requested one is built."""
        if timeout == self.timeout:
            return self.client
        handle = self._handles.get(timeout)
        if handle is None:
            handle = Client(host=f"http://{self.ip}:{self.port}", timeout=timeout)
            self._handles[timeout] = handle
        return handle

    def _request(self, content: str, images: list, timeout: float,
                 options: dict) -> str | None:
        """One native /api/chat call; the SDK base64-encodes image paths."""
        msg = {"role": "user",
               "content": content,
               "images": list(images)}
        response = self._handle(timeout).chat(
            model=self.model,
            messages=[msg],
            options=options or self.options,
        )
        if response and "message" in response and "content" in response["message"]:
            return response["message"]["content"]
        return None
