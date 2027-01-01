"""Microsoft's online voice over ONE connection, kept open between sentences.

edge-tts opens a new websocket for every sentence. On this laptop's network
(a company proxy intercepts outgoing connections) that cost about 0.9 s a
sentence while recently used, and about 3 s once idle for ten seconds or so.
Over one connection that stays open, the same sentence took 0.35 to 0.6 s
whatever the gap (measured 1 Dec 2026, gaps of 0.5 to 20 s).

Microsoft closes a socket that has been silent for about 35 s. Sending the
small speech.config message again every KEEPALIVE_SECONDS keeps it open
(websocket pings don't). So the socket is opened when a conversation starts,
kept alive while it lasts, and left to close after `keep_open_seconds`
without use.

It's assembled from edge-tts's own pieces (URL, headers, the Sec-MS-GEC
token, the SSML), so when Microsoft changes its service, upgrading edge-tts
fixes this too. Anything unexpected raises, and Speaker.render then uses
edge-tts's ordinary one-connection-per-sentence path for that sentence.
"""

from __future__ import annotations

import asyncio
import queue
import threading
import time
from xml.sax.saxutils import escape

KEEPALIVE_SECONDS = 15      # Microsoft drops a socket that's silent ~35 s
CONNECT_TIMEOUT = 10        # opening the socket: normally 0.5 to 2.5 s here
SENTENCE_TIMEOUT = 15       # one sentence's audio: normally under a second
MAX_SSML_BYTES = 4000       # longer text goes to edge-tts, which splits it
AUDIO_FORMAT = "audio-24khz-48kbitrate-mono-mp3"


class TooLong(ValueError):
    """Text too long for one request (not a fault of the connection)."""


def split_message(kind: str, data) -> tuple[dict, bytes]:
    """Headers and body of one message from Microsoft. Text messages are
    'headers CRLF CRLF body'; binary ones (audio) start with a two-byte
    header length. edge-tts's own parser folds those two bytes into the
    first header name, which is the X-RequestId matched on here."""
    if kind == "text":
        head, _, body = data.partition("\r\n\r\n")
        raw, payload = head.encode("utf-8"), body.encode("utf-8")
    else:
        size = int.from_bytes(data[:2], "big")
        raw, payload = data[2:2 + size], data[2 + size:]
    headers = dict(line.split(b":", 1) for line in raw.split(b"\r\n") if b":" in line)
    return headers, payload


class TwoLines:
    """Two connections to the voice service, used like one. A new sentence
    sometimes waits 1 to 2 s for its first sound, at random (31 Dec: "making the
    voice" was over a second in 36 of 58 answers). Not here within `after`
    seconds: the other line is asked too, and the first to have it wins. On 12
    sentences the slowest quarter went from over 2.2 s to over 1.1 s."""

    def __init__(self, first, second, after: float = 0.6):
        self.lines, self.after = [first, second], after
        self._busy = {id(first): 0, id(second): 0}
        self._quick = first             # the line that had the last sentence first
        self._guard = threading.Lock()

    @property
    def is_open(self) -> bool:
        return any(line.is_open for line in self.lines)

    @property
    def connects(self) -> int:
        return sum(line.connects for line in self.lines)

    def open(self) -> None:
        for line in self.lines:
            line.open()

    def close(self) -> None:
        for line in self.lines:
            line.close()

    def _ask(self, line, args, out: queue.Queue) -> None:
        with self._guard:
            self._busy[id(line)] += 1

        def run() -> None:
            try:
                answer = line.synthesize(*args)
            except BaseException as e:
                answer = e
            with self._guard:
                self._busy[id(line)] -= 1
                if out.empty() and not out.won and not isinstance(answer, BaseException):
                    self._quick, out.won = line, True
            out.put(answer)
        threading.Thread(target=run, daemon=True, name="voice-line").start()

    def synthesize(self, text: str, voice: str, rate: str = "+0%", pitch: str = "+0Hz") -> bytes:
        with self._guard:               # one still busy with a lost sentence comes second
            order = sorted(self.lines, key=lambda line: (self._busy[id(line)], line is not self._quick))
        args, out = (text, voice, rate, pitch), queue.Queue()
        out.won = False
        self._ask(order[0], args, out)
        asked = 1
        try:
            answer = out.get(timeout=self.after)
        except queue.Empty:
            self._ask(order[1], args, out)
            asked, answer = 2, out.get()
        if isinstance(answer, BaseException) and asked == 2:
            answer = out.get()
        if isinstance(answer, BaseException):
            raise answer
        return answer


class LiveVoice:
    """synthesize() from any thread; the socket lives on this object's own
    event loop thread. open() when a reply is coming soon (a conversation
    starting), so the first sentence finds the socket ready.

    `connect`, for tests: an async callable returning a websocket-like
    object (send_str, receive, close, closed)."""

    def __init__(self, keep_open_seconds: float = 300, connect=None):
        # edge-tts internals: if a future version moves them, this raises
        # and Speaker carries on without the live connection.
        from edge_tts import communicate
        from edge_tts.data_classes import TTSConfig

        for name in ("connect_id", "date_to_string", "mkssml",
                     "remove_incompatible_characters", "ssml_headers_plus_data"):
            if not callable(getattr(communicate, name, None)):
                raise ImportError(f"edge_tts.communicate.{name} is missing")
        self._edge = communicate
        self._tts_config = TTSConfig
        self.keep_open_seconds = float(keep_open_seconds)
        self._connect = connect or self._open_socket
        self._loop = asyncio.new_event_loop()
        threading.Thread(target=self._loop.run_forever, daemon=True,
                         name="live-voice").start()
        # One sentence (or keep-alive) at a time. Made on the loop it guards:
        # before Python 3.10 a lock belongs to the loop current where it's made.
        self._lock = asyncio.run_coroutine_threadsafe(self._new_lock(), self._loop).result(5)
        self._ws = None
        self._session = None
        self._inbox: asyncio.Queue | None = None
        self._reader = None
        self._keeper = None
        self._last_used = 0.0           # monotonic: last sentence, or open()
        self._last_sent = 0.0           # monotonic: last message sent
        self._closed = False            # close() stops the loop for good
        self.connects = 0               # sockets opened so far (tests, --setup)

    # ---- called from any thread --------------------------------------
    @property
    def is_open(self) -> bool:
        ws = self._ws
        return ws is not None and not ws.closed

    def open(self) -> None:
        """Make sure the socket is open, or opening, without waiting."""
        if self._closed:
            return
        self._last_used = time.monotonic()
        asyncio.run_coroutine_threadsafe(self._open_quietly(), self._loop)

    def synthesize(self, text: str, voice: str, rate: str = "+0%",
                   pitch: str = "+0Hz") -> bytes:
        """One sentence's MP3 audio. Blocks; raises on any problem."""
        if self._closed:                # its loop has stopped: fail now, not at the timeout
            raise ConnectionError("the live voice connection is shut down")
        future = asyncio.run_coroutine_threadsafe(
            self._sentence(text, voice, rate, pitch), self._loop)
        try:
            return future.result(CONNECT_TIMEOUT + SENTENCE_TIMEOUT + 5)
        except BaseException:
            future.cancel()
            raise

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        future = asyncio.run_coroutine_threadsafe(self._shutdown(), self._loop)
        try:
            future.result(3)
        except Exception:
            pass
        self._loop.call_soon_threadsafe(self._loop.stop)

    # ---- the event loop's side ----------------------------------------
    @staticmethod
    async def _new_lock() -> asyncio.Lock:
        return asyncio.Lock()

    async def _open_quietly(self) -> None:
        try:
            async with self._lock:
                await self._ensure()
        except Exception:
            pass            # the next sentence tries again, then falls back

    async def _ensure(self) -> None:
        """Open the socket if it isn't. Caller holds the lock."""
        if self._ws is not None and not self._ws.closed:
            return
        await self._drop()
        ws = await asyncio.wait_for(self._connect(), CONNECT_TIMEOUT)
        self.connects += 1
        self._ws, self._inbox = ws, asyncio.Queue()
        self._reader = asyncio.ensure_future(self._read(ws, self._inbox))
        await self._send(self._config())
        if self._keeper is None or self._keeper.done():
            self._keeper = asyncio.ensure_future(self._keep_alive())

    async def _open_socket(self):
        import aiohttp
        from edge_tts.constants import SEC_MS_GEC_VERSION, WSS_HEADERS, WSS_URL
        from edge_tts.drm import DRM

        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(trust_env=True)
        for attempt in (1, 2):
            try:
                return await self._session.ws_connect(
                    f"{WSS_URL}&ConnectionId={self._edge.connect_id()}"
                    f"&Sec-MS-GEC={DRM.generate_sec_ms_gec()}"
                    f"&Sec-MS-GEC-Version={SEC_MS_GEC_VERSION}",
                    compress=15, headers=DRM.headers_with_muid(WSS_HEADERS),
                    ssl=getattr(self._edge, "_SSL_CTX", True))
            except aiohttp.ClientResponseError as e:
                # 403 when this computer's clock disagrees with Microsoft's:
                # edge-tts corrects it from the server's Date header. Once.
                if e.status != 403 or attempt == 2:
                    raise
                DRM.handle_client_response_error(e)

    async def _read(self, ws, inbox: asyncio.Queue) -> None:
        """Everything Microsoft sends goes to the inbox, then None when the
        socket closes, so a sentence waiting on it fails at once rather
        than at its timeout. Reading all the time also answers pings."""
        import aiohttp

        try:
            while True:
                msg = await ws.receive()
                if msg.type == aiohttp.WSMsgType.TEXT:
                    inbox.put_nowait(("text", msg.data))
                elif msg.type == aiohttp.WSMsgType.BINARY:
                    inbox.put_nowait(("binary", msg.data))
                elif msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSING,
                                  aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                    break
        except Exception:
            pass
        finally:
            inbox.put_nowait(None)

    async def _sentence(self, text: str, voice: str, rate: str, pitch: str) -> bytes:
        edge = self._edge
        ssml = edge.mkssml(self._tts_config(voice, rate, "+0%", pitch, "SentenceBoundary"),
                           escape(edge.remove_incompatible_characters(text)))
        if len(ssml.encode("utf-8")) > MAX_SSML_BYTES:
            raise TooLong("too long for one request")
        async with self._lock:
            try:
                await self._ensure()
                request = edge.connect_id()
                await self._send(edge.ssml_headers_plus_data(
                    request, edge.date_to_string(), ssml))
                audio = await self._collect(request.encode())
            except BaseException:
                await self._drop()      # never reuse a socket in an unknown state
                raise
        self._last_used = time.monotonic()
        return audio

    async def _collect(self, request: bytes) -> bytes:
        audio = bytearray()
        deadline = time.monotonic() + SENTENCE_TIMEOUT
        while True:
            item = await asyncio.wait_for(self._inbox.get(),
                                          max(0.01, deadline - time.monotonic()))
            if item is None:
                raise ConnectionError("Microsoft closed the voice connection")
            headers, body = split_message(*item)
            if headers.get(b"X-RequestId") != request:
                continue                # left over from an earlier sentence
            path = headers.get(b"Path")
            if path == b"audio" and body:
                audio += body
            elif path == b"turn.end":
                if not audio:
                    raise RuntimeError("Microsoft sent no audio")
                return bytes(audio)

    async def _keep_alive(self) -> None:
        """Resend speech.config after KEEPALIVE_SECONDS of quiet, so the
        socket survives pauses; close it after keep_open_seconds unused."""
        while self._ws is not None and not self._ws.closed:
            await asyncio.sleep(min(1.0, KEEPALIVE_SECONDS / 4))
            now = time.monotonic()
            if now - self._last_used > self.keep_open_seconds:
                async with self._lock:
                    await self._drop()
                return
            if now - self._last_sent >= KEEPALIVE_SECONDS and not self._lock.locked():
                async with self._lock:
                    try:
                        if self._ws is not None and not self._ws.closed:
                            await self._send(self._config())
                    except Exception:
                        await self._drop()
                        return

    async def _send(self, text: str) -> None:
        await self._ws.send_str(text)
        self._last_sent = time.monotonic()

    def _config(self) -> str:
        return (f"X-Timestamp:{self._edge.date_to_string()}\r\n"
                "Content-Type:application/json; charset=utf-8\r\n"
                "Path:speech.config\r\n\r\n"
                '{"context":{"synthesis":{"audio":{"metadataoptions":{'
                '"sentenceBoundaryEnabled":"false","wordBoundaryEnabled":"false"},'
                f'"outputFormat":"{AUDIO_FORMAT}"'
                "}}}}\r\n")

    async def _drop(self) -> None:
        ws, self._ws = self._ws, None
        reader, self._reader = self._reader, None
        if reader is not None:
            reader.cancel()
        if ws is not None:
            try:
                await asyncio.wait_for(ws.close(), 2)
            except Exception:
                pass

    async def _shutdown(self) -> None:
        if self._keeper is not None:
            self._keeper.cancel()
        await self._drop()
        if self._session is not None:
            try:
                await self._session.close()
            except Exception:
                pass
