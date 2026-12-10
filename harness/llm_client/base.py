"""Shared LLM client interface, reply budget, pacing and diagnostics.

Every provider client (Ollama, Strata, ...) implements the same surface so
callers (GuiDriver, Set-of-Mark, workflows) never need provider-specific
knowledge:

    client = get_llm_client()   # factory picks the provider from config
    text = client.send_message(prompt, ["/path/to/image.png"])

Contract: ``send_message`` returns the model's reply text, or ``None`` on
any failure. Callers rely on ``None`` to retry/reprompt, so no path raises.

Everything that is *policy* lives here, not in the provider classes: the reply
budget, the pacing queue, the retry escalation and the wording of a failure.
A provider subclass implements ``_request`` - how one chat request is put on
the wire and how its reply is read out - and nothing else, so two providers
cannot drift into behaving differently. That drift was not hypothetical: the
per-provider defaults for the reply budget diverged (120 s vs 300 s), and a run
on the shorter one recorded false failures.
"""

from __future__ import annotations

import threading
import time
from contextlib import contextmanager

from ..config import llm_timeout

__all__ = ["LlmClient", "DEFAULT_TIMEOUT", "MAX_TIMEOUT", "request_slot", "retry_options"]

# Global queue to serialize requests across all client instances.
_queue_lock = threading.Lock()
_last_request_time = 0.0
_min_interval = 0.5  # minimum seconds between requests to avoid overwhelming server

# Reply budget for one request, unless config.json raises it. Generous on
# purpose: requests are queued behind every machine testing in parallel against
# the same server, so a full-desktop vision request can sit waiting and still be
# healthy. A budget that is too small is not a harmless choice - a timed-out
# request is indistinguishable from a model with nothing to say, and once a
# detection's retries run out the run records a *wrong verdict* rather than a
# skipped check.
DEFAULT_TIMEOUT = 300.0

# Ceiling on the extra patience retry escalation adds. A budget set explicitly
# in config.json above this is honored as-is; escalation just stops adding.
MAX_TIMEOUT = 900.0

# How much longer each retry waits, on top of the configured budget.
RETRY_PATIENCE_FACTOR = 2.0


@contextmanager
def request_slot():
    """Hold the pacing lock for one provider request.

    Waits until at least ``_min_interval`` has elapsed since the previous
    request completed, then marks completion on exit (success or failure).
    """
    global _last_request_time
    with _queue_lock:
        wait_time = _min_interval - (time.time() - _last_request_time)
        if wait_time > 0:
            time.sleep(wait_time)
        try:
            yield
        finally:
            _last_request_time = time.time()


def resolve_timeout(options: dict | None, default: float) -> tuple[float, dict]:
    """Split a per-request ``timeout`` out of ``options``.

    Returns the effective reply budget and the remaining provider options, so a
    patience knob is never forwarded to the model as a sampling option. The
    ceiling never bites below the configured budget: escalation caps at
    ``MAX_TIMEOUT``, but a machine deliberately configured slower stays slower.
    """
    rest = dict(options or {})
    requested = rest.pop("timeout", None)
    if requested is None:
        return float(default), rest
    try:
        value = float(requested)
    except (TypeError, ValueError):
        return float(default), rest
    ceiling = max(MAX_TIMEOUT, float(default))
    return max(1.0, min(value, ceiling)), rest


def retry_options(attempt: int, client: "LlmClient | None" = None) -> dict | None:
    """Passthrough options for retry number ``attempt``.

    A timed-out vision request is indistinguishable from a model that had
    nothing to say: callers (correctly, given the contract above) treat ``None``
    as "no answer" and retry - but a whole detection chain can also give up and
    record a wrong verdict.  Full-desktop screenshots against a vision server
    that is also serving every other machine testing take minutes, so every
    retry after the first waits longer than the configured budget.

    Doubling is capped at ``MAX_TIMEOUT``, and a budget already at or above that
    ceiling needs no escalation - asking again with the same patience would just
    waste the attempt.
    """
    if attempt <= 0:
        return None
    base = getattr(client, "timeout", None)
    if not base:
        return None
    base = float(base)
    escalated = min(base * RETRY_PATIENCE_FACTOR, max(base, MAX_TIMEOUT))
    if escalated <= base:
        return None
    return {"timeout": escalated}


class LlmClient:
    """Base class for LLM vision servers: policy here, wire format in subclasses.

    Attributes:
        model: configured model name, or ``None`` if unset.
        client: connected transport handle, or ``None`` if not connected.
            Subclasses and callers use ``client`` truthiness as the
            "connected" check.
        timeout: the one reply budget, read from config here so no provider can
            carry its own default.
    """

    provider_name = "LLM"

    def __init__(self):
        self.model = None
        self.client = None
        self.timeout = llm_timeout() or DEFAULT_TIMEOUT

    def connect(self):
        """Establish the transport handle (``self.client``). Idempotent."""
        raise NotImplementedError

    def send_message(self, content: str, images: list | None = None,
                     options: dict | None = None) -> str | None:
        """Send one chat request with optional image file paths.

        ``options`` is a provider-specific passthrough (e.g. Ollama's
        ``num_ctx``); providers document what they honor.  One key is shared by
        every provider and never forwarded to the model: ``timeout``, this
        request's reply budget in seconds (see ``retry_options``).
        """
        if not self.model:
            print("ERROR: No model.", flush=True)
            return None
        if not self.client:
            print("ERROR: Not connected!!", flush=True)
            return None

        timeout, provider_options = resolve_timeout(options, self.timeout)
        started = time.monotonic()
        try:
            with request_slot():
                reply = self._request(content, list(images or []), timeout, provider_options)
            return reply
        except Exception as exc:
            self._report_failure(exc, time.monotonic() - started, timeout)
            return None

    def _request(self, content: str, images: list, timeout: float,
                 options: dict) -> str | None:
        """Put one chat request on the wire; return the reply text or ``None``.

        Provider-specific work only. ``timeout`` is the already-resolved reply
        budget and ``options`` the passthrough options with the shared keys
        removed. Raise on transport failure: ``send_message`` turns that into
        ``None`` with identical diagnostics for every provider.
        """
        raise NotImplementedError

    def _report_failure(self, exc: Exception, waited: float, timeout: float) -> None:
        """Log one failed request. Name the wait: a timeout usually means a
        queued or under-provisioned server, not a broken request, and the number
        is what tells those apart in a run log."""
        if isinstance(exc, TimeoutError) or "timed out" in str(exc).lower():
            print(f"ERROR: {self.provider_name} request timed out after {waited:.0f}s "
                  f"(budget {timeout:.0f}s, model {self.model})", flush=True)
        else:
            print(f"ERROR: {self.provider_name} request failed: {exc} "
                  f"(waited {waited:.0f}s, budget {timeout:.0f}s, model {self.model})",
                  flush=True)
