"""A page in Edge, out of sight, for the tests that need a real one."""
import asyncio
import atexit
import base64
import json
import os
import socket
import subprocess
import tempfile
from pathlib import Path

EDGE = next((p for p in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                         r"C:\Program Files\Microsoft\Edge\Application\msedge.exe") if os.path.exists(p)), None)
# name, width, height, seen from afar, scale
SIZES = [("card", 460, 150, 0, 1.5), ("laptop", 1280, 800, 0, 1.5), ("full hd", 1920, 1080, 0, 1), ("tv", 1280, 720, 1, 1.5),
         ("projector", 1024, 768, 1, 1), ("turned", 800, 1280, 0, 1), ("phone-shaped", 412, 860, 0, 1.5), ("half", 700, 760, 0, 1),
         ("small", 800, 500, 0, 1), ("wide", 2560, 1080, 0, .6), ("4k desk", 2560, 1440, 0, .6), ("old", 1024, 768, 0, 1),
         ("tv full hd", 1920, 1080, 1, 1), ("old projector", 800, 600, 1, 1)]
ascii_js = lambda v: json.dumps(v).replace("</", "<\\/")


class Browser:
    """The page in Edge, out of sight, at any size."""

    def __init__(self, html, port=9347):
        self.dir = Path(tempfile.mkdtemp(prefix="jarvis_window_"))
        (self.dir / "page.html").write_text(html, encoding="utf-8")
        # A free port: a browser left over from a run that was cut short kept the
        # old one, and the next run talked to it until it timed out (31 Dec).
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port, self.n = s.getsockname()[1], 0

    async def __aenter__(self):
        import aiohttp
        self.proc = subprocess.Popen([EDGE, "--headless=new", f"--remote-debugging-port={self.port}", f"--user-data-dir={self.dir / 'edge'}",
                                      "--hide-scrollbars", "--ignore-gpu-blocklist", "--use-angle=d3d11", "--enable-gpu", "about:blank"],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        atexit.register(self._stop)
        self.http = aiohttp.ClientSession()
        for _ in range(100):
            try:
                tabs = await (await self.http.get(f"http://127.0.0.1:{self.port}/json")).json()
                break
            except Exception:
                await asyncio.sleep(0.1)
        self.ws = await self.http.ws_connect([t for t in tabs if t["type"] == "page"][0]["webSocketDebuggerUrl"], max_msg_size=0)
        return self

    async def __aexit__(self, *_):
        try:
            await asyncio.wait_for(self.ask("Browser.close"), 3)
        except Exception:
            pass
        finally:
            self._stop()
        await self.http.close()

    def _stop(self):
        """With its child processes: killing only the first one leaves a dozen behind."""
        if os.name == "nt" and self.proc.poll() is None:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.proc.pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.proc.kill()

    async def ask(self, method, **params):
        self.n += 1
        await self.ws.send_json({"id": self.n, "method": method, "params": params})
        while True:
            got = json.loads((await asyncio.wait_for(self.ws.receive(), 30)).data)
            if got.get("id") == self.n:
                return got.get("result") or got

    async def js(self, code):
        r = await self.ask("Runtime.evaluate", expression=code, awaitPromise=True)
        return r["result"].get("value", r.get("exceptionDetails"))

    async def size(self, w, h, scale=1.0):
        await self.ask("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=scale, mobile=False)

    async def open(self):
        await self.ask("Page.navigate", url=(self.dir / "page.html").as_uri())
        for _ in range(100):
            if await self.js("document.readyState==='complete' && !!window.jvMonitor"):
                return
            await asyncio.sleep(0.05)

    async def shot(self, path):
        Path(path).write_bytes(base64.b64decode((await self.ask("Page.captureScreenshot"))["data"]))
