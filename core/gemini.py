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

Since 31 Dec 2026 the models may be OpenRouter's instead (assistant.service):
core/openrouter.py answers in Google's shapes, and everything here is the same.
"""

from __future__ import annotations

import queue
import threading
import time

from google import genai
from google.genai import types

from core import telemetry

# Codes that mean "this model can't serve you right now" rather than "your
# request is wrong", so a different model is worth trying:
#   404 retired, or not offered to this key     408 / 504 deadline
#   429 quota (counted per model on the free tier)
#   500 / 502 / 503 server trouble ("high demand")
#   402 the prepaid credit is used up
TRANSIENT_CODES = {402, 404, 408, 429, 500, 502, 503, 504}
NO_CREDIT = 402             # the whole account: no use asking its other models

# Google's documented placeholder for replaying a function call that a
# *different* model produced (after a mid-conversation failover). Gemini 3
# rejects a replayed call with no signature at all.
FOREIGN_SIGNATURE = b"skip_thought_signature_validator"

_NUMBERS = ("no", "one", "two", "three", "four", "five", "six", "seven", "eight")
# Idle longer than this and the connection to Google is treated as cold.
# Microsoft's voice, through the same company proxy, was warm 1.5 s after a
# request and cold 4 s after (see core/voice_out.py), so the same short
# window here. See Gemini.warm_up for Gemini's own measurements.
COLD_AFTER_SECONDS = 1.5
SLOW_FOR = 300.0             # seconds a model that lost to the next one counts as slow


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


def error_label(exc: BaseException) -> str:
    """A few words for logs and --setup: '503 UNAVAILABLE', 'timed out',
    'certificate check failed'. Cutting short_error() at its first colon,
    as before, turned an SSL error into '[SSL'."""
    code = status_of(exc)
    if code is not None:
        return f"{code} {getattr(exc, 'status', '') or ''}".strip()
    text = str(exc)
    if "CERTIFICATE_VERIFY_FAILED" in text or "certificate verify failed" in text:
        return "certificate check failed"
    if "SSL" in text:
        return "secure connection failed"
    names = " ".join(c.__name__ for c in type(exc).__mro__).lower()
    if "timeout" in names or "timed out" in text.lower():
        return "timed out"
    return type(exc).__name__


def _benched(seconds: float) -> str:
    return (f"benched {seconds / 60:.0f} min, " if seconds >= 60 else
            f"resting {seconds:.0f} s, " if seconds > 0 else "")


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
        ours = any(getattr(e, "service", "") == "openrouter" for _, e in self.failures)
        if NO_CREDIT in codes:
            if any(getattr(e, "why", "") == "limit" for _, e in self.failures):
                return (f"I've reached the spending limit on my OpenRouter key, {address}. "
                        "Raise it there and I'm back.")
            return (f"My {'OpenRouter' if ours else 'Google'} credit has run out, {address}. "
                    "Top it up and I'm back.")
        if ours or any("@" in m for m, _e in self.failures):
            return (f"None of the hosts I'm allowed to use is answering right now, {address}. "
                    "I haven't sent it anywhere else. Give it a minute and ask again.")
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
        if cfg.service == "openrouter":
            from core import openrouter
            self.client = openrouter.Client(cfg.secret(cfg.model_key), timeout)
        else:
            self.client = genai.Client(
                api_key=cfg.secret(cfg.model_key),
                http_options=types.HttpOptions(timeout=int(timeout * 1000)))
        self._lock = threading.Lock()
        # Ask the next model too when a streamed reply has sent nothing for
        # this long (stream(); 0 turns it off).
        self.hedge_after = float(cfg.get("assistant.hedge_after_seconds", 6))
        # A model that has just lost to the next one is likely slow again: for a
        # few minutes that one is asked sooner (30 Dec: 6 s of silence, ten times).
        self.hedge_slow = float(cfg.get("assistant.hedge_when_slow_seconds", 2.5))
        if cfg.service == "openrouter":         # its everyday model starts within a second (31 Dec)
            self.hedge_after = float(cfg.get("assistant.openrouter.hedge_after_seconds", 2.0))
            self.hedge_slow = min(self.hedge_slow, 1.2)
        self._slow: dict[str, float] = {}       # model -> until when (monotonic)
        # model -> (monotonic time it's allowed first again, strikes in a row)
        self._bench: dict[str, tuple[float, int]] = {}
        self._last_used = 0.0       # monotonic end of the last request or warm-up
        self._warming = False

    # ------------------------------------------------------------------
    def warm_up(self, max_idle: float = COLD_AFTER_SECONDS) -> None:
        """In the background, wake the connection to Google if it's been
        idle over `max_idle` seconds.

        Measured on this network (1 Dec 2026): back to back, a streamed
        reply's first text came in 0.7 s; after 10 to 30 s idle it was often
        2 to 3 s. Whatever goes cold slows the first request(s) after the
        gap, whichever they are: a models.get (no quota used) sent first
        took the hit itself (up to 2.2 s), and a request sent alongside it
        was slow too. So a warm-up helps when it has finished shortly before
        the real request, and only partly when it's still running. jarvis.py
        fires it when the user starts speaking and again at their pause; the
        brain fires it while a tool runs (the next request follows the
        tool). Never wait on it before a request: sending the request alone
        is faster than waiting for a cold warm-up and then sending it."""
        with self._lock:
            if self._warming or time.monotonic() - self._last_used < max_idle:
                return
            self._warming = True

        def run() -> None:
            try:
                self.client.models.get(model=self.models()[0])
            except Exception:
                pass                    # the real request will report problems
            finally:
                with self._lock:
                    self._last_used = time.monotonic()
                    self._warming = False

        threading.Thread(target=run, daemon=True, name="gemini-warmup").start()

    def _used(self) -> None:
        with self._lock:
            self._last_used = time.monotonic()

    # ------------------------------------------------------------------
    def models(self, chain: list[str] | None = None) -> list[str]:
        """The order to try models in right now. Healthy ones keep their
        config order; benched ones go to the back (soonest-free first)
        rather than being dropped. If everything is benched, trying anyway
        beats refusing outright. `chain`: another list than the main one
        (solve_carefully's stronger models); the bench is shared."""
        chain = list(chain or self.cfg.models)
        now = time.monotonic()
        with self._lock:
            ready = [m for m in chain if self._bench.get(m, (0.0, 0))[0] <= now]
            benched = sorted((m for m in chain if m not in ready),
                             key=lambda m: self._bench[m][0])
        return ready + benched

    def all_resting(self) -> bool:
        """Every model of the main chain is benched: Google is down for us."""
        now = time.monotonic()
        with self._lock:
            return all(self._bench.get(m, (0.0, 0))[0] > now for m in self.cfg.models)

    def _bench_model(self, model: str, exc: BaseException) -> float:
        if status_of(exc) == NO_CREDIT:         # not this model's doing
            return 0.0
        rest = getattr(exc, "rest", None)       # it knows itself how long
        if rest is not None:
            if rest > 0:
                with self._lock:
                    self._bench[model] = (time.monotonic() + rest, self._bench.get(model, (0.0, 0))[1])
            return rest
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

    def _hedge_wait(self, model: str, usual: float) -> float:
        slow = self._slow.get(model, 0.0) > time.monotonic()
        return min(usual, self.hedge_slow) if slow and self.hedge_slow > 0 else usual

    # ------------------------------------------------------------------
    def generate(self, contents, config, models: list[str] | None = None):
        """Call generate_content, failing over between models.

        contents: a list, or a callable model -> list (the brain uses that
        to adjust replayed function calls for whichever model gets the turn).
        models: the chain to use instead of the main one.
        Returns (response, model_that_answered). Raises AllModelsBusy if
        every model was busy, or the original error straight away when it's
        one a different model wouldn't fix (bad request, bad key)."""
        give_up = float(self.cfg.get("assistant.give_up_after_seconds", 40))
        start = time.monotonic()
        failures: list[tuple[str, BaseException]] = []
        for model in self.models(models):
            if failures and time.monotonic() - start > give_up:
                break
            try:
                resp = self.client.models.generate_content(
                    model=model,
                    contents=contents(model) if callable(contents) else contents,
                    config=config)
            except Exception as e:
                self._used()
                if not is_transient(e):
                    raise
                wait = self._bench_model(model, e)
                failures.append((model, e))
                telemetry.note(f"{model}: {error_label(e)}, trying the next model", level="warn")
                if self.verbose:
                    print(f"   [model] {model}: {error_label(e)}"
                          f" - {_benched(wait)}trying the next model")
                if status_of(e) == NO_CREDIT:
                    break
                continue
            self._used()
            self._clear(model)
            return resp, model
        raise AllModelsBusy(failures)

    def stream(self, contents, config, models: list[str] | None = None,
               hedge: float | None = None, first_within: float = 0.0, stopped=None):
        """Like generate(), but yields (chunk, model) as the reply arrives.

        Failover happens only BEFORE the first chunk: a busy model fails
        there (503, 504, timeout), and once words are being spoken,
        switching model would say them twice. An error after the first
        chunk propagates to the caller, which keeps what was said.

        Hedged (the main chain only): when a model has sent nothing for
        assistant.hedge_after_seconds, the next model is asked too, and the
        first to answer is used; the other is closed (or benched, if it
        fails). A busy model used to cost its whole 20 s deadline before the
        next was tried (24.5 s and 42 s waits in the 8 Dec log). A shorter
        deadline wouldn't do: a tool call arrives whole, so a big one (a
        show_visual page) sends nothing for 11-26 s from a model that's
        working fine (measured 8 Dec), and would be thrown away. At most two
        models are asked at once; a short reply's first words normally take
        0.7-3 s, so ordinary turns never send a second request.

        For another chain, `hedge` is that wait (none by default), and with
        `first_within` it raises AllModelsBusy when nobody has said anything
        by then (seconds; 29 Dec: a silent model cost its whole 90).

        `stopped()`: the user cut in. Nobody waits any longer then: it ends
        with nothing, and late answers are closed."""
        give_up = float(self.cfg.get("assistant.give_up_after_seconds", 40))
        watched = hedge is None and models is None      # the everyday chain
        if hedge is None:
            hedge = self.hedge_after if models is None else 0.0
        start = time.monotonic()
        queued = list(self.models(models))
        results: queue.Queue = queue.Queue()
        attempts: list[dict] = []
        failures: list[tuple[str, BaseException]] = []
        fatal: BaseException | None = None
        running = 0

        def launch(model: str) -> None:
            attempt = {"model": model, "started": time.monotonic()}
            attempts.append(attempt)

            def run() -> None:
                try:
                    chunks = iter(self.client.models.generate_content_stream(
                        model=model,
                        contents=contents(model) if callable(contents) else contents,
                        config=config))
                    first = next(chunks, None)
                except BaseException as e:   # noqa: BLE001 - handed to the waiting thread
                    results.put((attempt, None, None, e))
                    return
                results.put((attempt, chunks, first, None))

            threading.Thread(target=run, daemon=True, name=f"gemini-{model}").start()

        if not queued:
            raise AllModelsBusy([])
        launch(queued.pop(0))
        running = 1
        while running:
            timeout = None
            # The newest attempt still waiting: once it has been silent for
            # `hedge` seconds (all the others longer), ask the next model.
            newest = max((a for a in attempts if not a.get("done")), key=lambda a: a["started"])
            if (hedge > 0 and queued and running < 2 and fatal is None
                    and time.monotonic() - start <= give_up):
                wait_for = self._hedge_wait(newest["model"], hedge) if watched else hedge
                timeout = max(0.0, newest["started"] + wait_for - time.monotonic())
            left = start + first_within - time.monotonic() if first_within > 0 else None
            if left is not None:
                timeout = max(0.0, left if timeout is None else min(timeout, left))
            until = None if timeout is None else time.monotonic() + timeout
            try:
                while True:
                    if stopped is not None and stopped():
                        self._settle_losers(results, running)
                        return
                    rest = None if until is None else max(0.0, until - time.monotonic())
                    try:
                        attempt, chunks, first, err = results.get(
                            timeout=rest if stopped is None else 0.05 if rest is None else min(rest, 0.05))
                        break
                    except queue.Empty:
                        if until is not None and time.monotonic() >= until:
                            raise
            except queue.Empty:
                if left is not None and time.monotonic() - start >= first_within:
                    self._settle_losers(results, running)
                    waited = [(a["model"], TimeoutError(f"nothing after {first_within:.0f} s"))
                              for a in attempts if not a.get("done")]
                    raise AllModelsBusy(failures + waited)
                model = queued.pop(0)
                telemetry.note(f"{newest['model']}: silent, asking {model} too", level="warn")
                if self.verbose:
                    print(f"   [model] {newest['model']}: nothing after "
                          f"{time.monotonic() - newest['started']:.0f} s, asking {model} too")
                launch(model)
                running += 1
                continue
            running -= 1
            attempt["done"] = True
            self._used()
            if err is not None:
                if not is_transient(err):
                    fatal = fatal or err        # another attempt may still answer
                else:
                    wait = self._bench_model(attempt["model"], err)
                    failures.append((attempt["model"], err))
                    telemetry.note(f"{attempt['model']}: {error_label(err)}", level="warn")
                    if self.verbose:
                        waiting = [a["model"] for a in attempts if not a.get("done")]
                        still = (f"still waiting for {waiting[0]}" if waiting
                                 else "trying the next model")
                        print(f"   [model] {attempt['model']}: {error_label(err)}"
                              f" - {_benched(wait)}{still}")
                    if status_of(err) == NO_CREDIT:
                        queued.clear()
                if (running == 0 and fatal is None and queued
                        and time.monotonic() - start <= give_up):
                    launch(queued.pop(0))
                    running = 1
                continue
            self._clear(attempt["model"])
            if running:
                self._settle_losers(results, running)
            model = attempt["model"]
            if watched:
                if time.monotonic() - attempt["started"] < self.hedge_slow:
                    self._slow.pop(model, None)
                for a in attempts:
                    if not a.get("done"):
                        self._slow[a["model"]] = time.monotonic() + SLOW_FOR
            try:
                if first is not None:
                    yield first, model
                for chunk in chunks:
                    yield chunk, model
            except Exception as e:
                if is_transient(e):         # asked again, the next one gets it
                    self._bench_model(model, e)
                raise
            finally:
                self._used()
            return
        if fatal is not None:
            raise fatal
        raise AllModelsBusy(failures)

    def _settle_losers(self, results: queue.Queue, count: int) -> None:
        """A hedged request was answered by another model: in the background,
        close the late answers (Google stops writing them) and bench the
        models that fail."""
        def run() -> None:
            for _ in range(count):
                try:
                    attempt, chunks, _first, err = results.get(timeout=120)
                except queue.Empty:
                    return
                if err is not None:
                    if is_transient(err):
                        self._bench_model(attempt["model"], err)
                    continue
                close = getattr(chunks, "close", None)
                if callable(close):
                    try:
                        close()
                    except Exception:
                        pass

        threading.Thread(target=run, daemon=True, name="gemini-losers").start()


def long_request(seconds: float) -> types.HttpOptions:
    """Per-request options for a call allowed to run past the usual
    request_timeout_seconds (a hard problem's thinking, a long document).

    The timeout alone isn't enough (google-genai 2.22, found 2 Dec 2026):
    the SDK sends the deadline to Google as an X-Server-Timeout header, but
    it writes that header into the client's own shared headers on the first
    request and only fills it in when it's missing, so every later request
    carried the client's 20 s and Google answered 504 DEADLINE_EXCEEDED at
    20 s, whatever timeout the request asked for. Per-request headers do
    override the client's, so the header is set here explicitly."""
    return types.HttpOptions(timeout=int(seconds * 1000),
                             headers={"X-Server-Timeout": str(int(seconds))})


_shared: Gemini | None = None
_shared_lock = threading.Lock()


def shared(cfg) -> Gemini:
    """The process-wide Gemini, created on first use."""
    global _shared
    with _shared_lock:
        if _shared is None:
            _shared = Gemini(cfg)
        return _shared
