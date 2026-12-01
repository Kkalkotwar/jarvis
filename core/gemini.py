"""Gemini calls that survive a busy model.

Google's servers regularly turn one model away under load ("503 This model is
currently experiencing high demand", or a request that just hangs) while its
sibling models answer in a second or two. So nothing calls generate_content
directly. Everything goes through Gemini.generate(), which:

  - puts a hard deadline on every request (the SDK default is to wait forever),
  - on a busy / quota / timeout error moves straight on to the next model in
    assistant.fallback_models instead of failing the turn,
  - benches the busy model for a few minutes so the following requests skip
    it rather than paying its timeout again, then quietly retries it later.

One instance per process (shared()), so a model the brain found busy is
skipped by look_at_screen too.
"""

from __future__ import annotations

import threading
import time

from google import genai
from google.genai import types

# Codes that mean "this model can't serve you right now" rather than "your
# request is wrong", so a different model is worth trying:
#   404 retired, or not offered to this key     408 / 504 deadline
#   429 quota (counted per model on the free tier)
#   500 / 502 / 503 server trouble ("high demand")
TRANSIENT_CODES = {404, 408, 429, 500, 502, 503, 504}

# Google's documented placeholder for replaying a function call that a
# *different* model produced (after a mid-conversation failover). Gemini 3
# rejects a replayed call with no signature at all.
FOREIGN_SIGNATURE = b"skip_thought_signature_validator"

_NUMBERS = ("no", "one", "two", "three", "four", "five", "six", "seven", "eight")


def status_of(exc: BaseException) -> int | None:
    """HTTP status of a google-genai APIError, else None."""
    code = getattr(exc, "code", None)
    return code if isinstance(code, int) else None


def is_transient(exc: BaseException) -> bool:
    """Would a different model (or the same one, later) plausibly succeed?"""
    code = status_of(exc)
    if code is not None:
        return code in TRANSIENT_CODES
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return True
    # httpx's timeouts / connection drops (ReadTimeout, ConnectError,
    # RemoteProtocolError...) all descend from TransportError. Matched by
    # name so this module doesn't import httpx itself.
    names = " ".join(c.__name__ for c in type(exc).__mro__).lower()
    return "timeout" in names or "transporterror" in names


def short_error(exc: BaseException) -> str:
    """One line, no JSON dump: '503 UNAVAILABLE: This model is currently...'"""
    code = status_of(exc)
    if code is None:
        return (str(exc) or type(exc).__name__)[:160]
    status = getattr(exc, "status", "") or ""
    msg = (getattr(exc, "message", "") or "").strip()
    head = f"{code} {status}".strip()
    return f"{head}: {msg[:140]}" if msg else head


class AllModelsBusy(RuntimeError):
    """Every model in the chain was busy, out of quota or timed out."""

    def __init__(self, failures: list[tuple[str, BaseException]]):
        self.failures = failures
        super().__init__("; ".join(f"{m}: {short_error(e)}" for m, e in failures)
                         or "no Gemini models configured")

    def spoken(self, address: str) -> str:
        """What JARVIS says out loud, instead of a raw error dump."""
        n = len(self.failures)
        count = _NUMBERS[n] if n < len(_NUMBERS) else str(n)
        models = "model" if n == 1 else "models"
        codes = {status_of(e) for _, e in self.failures}
        if codes == {429}:
            return (f"I've hit Gemini's free-tier rate limit, {address}, on all "
                    f"{count} {models} I'm set up with. It usually resets within "
                    "a minute, so try me again shortly.")
        if codes == {404}:
            return (f"None of the Gemini models in my config exist any more, "
                    f"{address}. Update assistant.model in config.yaml.")
        return (f"Google's Gemini servers are swamped right now, {address}. "
                f"I tried {count} {models} and none of them answered. Give it a "
                "minute and ask again.")


class Gemini:
    def __init__(self, cfg, verbose: bool = True):
        self.cfg = cfg
        self.verbose = verbose
        timeout = float(cfg.get("assistant.request_timeout_seconds", 20))
        # The SDK also sends this deadline to the server, which then answers
        # 504 at the deadline instead of leaving the request hanging.
        self.client = genai.Client(
            api_key=cfg.secret("GEMINI_API_KEY"),
            http_options=types.HttpOptions(timeout=int(timeout * 1000)))
        self._lock = threading.Lock()
        # model -> (monotonic time it's allowed first again, strikes in a row)
        self._bench: dict[str, tuple[float, int]] = {}

    # ------------------------------------------------------------------
    def models(self) -> list[str]:
        """The order to try models in right now. Healthy ones keep their
        config order; benched ones go to the back (soonest-free first)
        rather than being dropped. If everything is benched, trying anyway
        beats refusing outright."""
        chain = self.cfg.models
        now = time.monotonic()
        with self._lock:
            ready = [m for m in chain if self._bench.get(m, (0.0, 0))[0] <= now]
            benched = sorted((m for m in chain if m not in ready),
                             key=lambda m: self._bench[m][0])
        return ready + benched

    def _bench_model(self, model: str, exc: BaseException) -> float:
        base = float(self.cfg.get("assistant.model_cooldown_seconds", 300))
        with self._lock:
            strikes = self._bench.get(model, (0.0, 0))[1] + 1
            # Still busy after its break? Double the next one, up to 8x.
            wait = base * min(2 ** (strikes - 1), 8)
            if status_of(exc) == 404:      # gone for good; check again tomorrow
                wait = 24 * 3600
            self._bench[model] = (time.monotonic() + wait, strikes)
        return wait

    def _clear(self, model: str) -> None:
        with self._lock:
            self._bench.pop(model, None)

    # ------------------------------------------------------------------
    def generate(self, contents, config):
        """Call generate_content, failing over between models.

        contents: a list, or a callable model -> list (the brain uses that
        to adjust replayed function calls for whichever model gets the turn).
        Returns (response, model_that_answered). Raises AllModelsBusy if
        every model was busy, or the original error straight away when it's
        one a different model wouldn't fix (bad request, bad key)."""
        give_up = float(self.cfg.get("assistant.give_up_after_seconds", 40))
        start = time.monotonic()
        failures: list[tuple[str, BaseException]] = []
        for model in self.models():
            if failures and time.monotonic() - start > give_up:
                break
            try:
                resp = self.client.models.generate_content(
                    model=model,
                    contents=contents(model) if callable(contents) else contents,
                    config=config)
            except Exception as e:
                if not is_transient(e):
                    raise
                wait = self._bench_model(model, e)
                failures.append((model, e))
                if self.verbose:
                    print(f"   [model] {model}: {short_error(e).split(':')[0]}"
                          f" - benched {wait / 60:.0f} min, trying the next model")
                continue
            self._clear(model)
            return resp, model
        raise AllModelsBusy(failures)


_shared: Gemini | None = None
_shared_lock = threading.Lock()


def shared(cfg) -> Gemini:
    """The process-wide Gemini, created on first use."""
    global _shared
    with _shared_lock:
        if _shared is None:
            _shared = Gemini(cfg)
        return _shared
