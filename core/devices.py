"""A headset plugged in or out (29 Dec 2026): the microphone and the speakers
follow what Windows uses by default. A microphone near the mouth is what makes
JARVIS usable in noise, so switching to one mustn't need a restart.

One small thread asks Windows every three seconds (~0.1 ms once warm). Other
systems keep the device they started with.
"""
from __future__ import annotations

import threading
import time


def default_devices():
    """(microphone, speakers): Windows' ids for the default ones; None if it can't say."""
    from pycaw.pycaw import AudioUtilities

    ids = []
    for find in (AudioUtilities.GetMicrophone, AudioUtilities.GetSpeakers):
        try:
            device = find()
            ids.append(device.GetId() if hasattr(device, "GetId") else device.id)
        except Exception:
            ids.append(None)
    return tuple(ids)


class DeviceWatch:
    def __init__(self, ids=default_devices, on_mic=None, on_speakers=None, every: float = 3.0):
        self.ids, self.every = ids, every
        self._call = (on_mic, on_speakers)
        self._known = [None, None]
        self._stop = threading.Event()

    def look(self) -> None:
        for i, now in enumerate(self.ids()):
            if now is None:                 # between two devices: ask again next time
                continue
            before, self._known[i] = self._known[i], now
            if before is not None and before != now and self._call[i] is not None:
                self._call[i]()

    def start(self) -> None:
        threading.Thread(target=self._run, daemon=True, name="device-watch").start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        try:
            import comtypes

            comtypes.CoInitialize()
            self.ids()
        except Exception:
            return                          # not Windows
        failed = 0
        while not self._stop.wait(self.every) and failed < 5:
            try:
                self.look()
                failed = 0
            except Exception as e:
                failed += 1
                print(f"[audio] couldn't follow a device change ({e})")
                time.sleep(1)
