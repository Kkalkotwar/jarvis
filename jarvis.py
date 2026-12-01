#!/usr/bin/env python3
"""
    ▄▄▄· ▄▄▄  ▌ ▐·▪  .▄▄ ·
    ▄█▀▄ ▀▄ █·▪█·█▌██ ▐█ ▀.     J A R V I S
    ▐█▄▄▌▐▀▀▄ ▐█▐█•▐█·▄▀▀▀█▄    a personal assistant that actually does things

Run it:
    python jarvis.py            voice mode — say "Jarvis", then talk
    python jarvis.py --text     type instead of talk (good for testing)
    python jarvis.py --setup    check that everything is installed correctly
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import threading
import time
from pathlib import Path

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")  # no pygame banner
sys.path.insert(0, str(Path(__file__).resolve().parent))

from core.brain import Brain          # noqa: E402
from core.config import Config        # noqa: E402
from core.consent import describe_action, parse_yes_no  # noqa: E402
from core.memory import Memory        # noqa: E402
from skills.registry import Registry  # noqa: E402

# Non-blocking "did the user try to interrupt me" keypress check, used by
# barge-in in push mode. Windows fires on any single key; POSIX (no raw
# terminal mode here) needs a full Enter press.
if sys.platform == "win32":
    import msvcrt

    def _key_pressed() -> bool:
        if msvcrt.kbhit():
            msvcrt.getch()  # consume it
            return True
        return False
else:
    import select

    def _key_pressed() -> bool:
        ready, _, _ = select.select([sys.stdin], [], [], 0)
        if ready:
            sys.stdin.readline()
            return True
        return False

BANNER = r"""
   ╦┌─┐┬─┐┬  ┬┬┌─┐
   ║├─┤├┬┘└┐┌┘│└─┐     online
  ╚╝┴ ┴┴└─ └┘ ┴└─┘
"""

# Shut JARVIS down (any phrase starting "goodbye" does too).
GOODBYES = {"goodbye jarvis", "shut down", "shutdown", "power down",
            "goodnight jarvis", "good night jarvis", "exit", "quit"}
# End the conversation without shutting down: voice mode stops listening
# for follow-ups and waits for the wake word / ENTER again. In text mode,
# where there's nothing to go back to, these quit.
SIGN_OFFS = {"bye", "bye bye", "bye jarvis", "ok bye", "okay bye", "that's all",
             "thats all", "that's all jarvis", "thats all jarvis", "that's all for now",
             "thanks that's all", "thank you that's all", "stop listening", "go to sleep"}


def exit_intent(text: str) -> str | None:
    """'quit', 'end' (the conversation, not JARVIS) or None for anything else.
    Whisper adds punctuation ("Bye, Jarvis."), so that's stripped first."""
    clean = " ".join(re.sub(r"[^\w\s']", " ", text.lower()).split())
    if clean in GOODBYES or clean.startswith("goodbye"):
        return "quit"
    if clean in SIGN_OFFS:
        return "end"
    return None


# ======================================================================
class Jarvis:
    def __init__(self, text_mode: bool = False):
        self.cfg = Config()
        self.text_mode = text_mode or not self.cfg.get("voice.enabled", True)

        self.memory = Memory(self.cfg.data_dir / "jarvis.db")

        self.registry = Registry(self.cfg, self.memory)
        loaded = self.registry.load_all()
        print(f"  skills online : {', '.join(loaded) or 'none'}")
        print(f"  tools ready   : {len(self.registry.names())}")

        self.speaker = None
        self.ears = None
        if not self.text_mode:
            from core.voice_in import Ears
            from core.voice_out import Speaker

            self.speaker = Speaker(self.cfg)
            self.ears = Ears(self.cfg, speaker=self.speaker)

        self.brain = Brain(self.cfg, self.registry, self.memory,
                           confirm_fn=self.confirm)
        self.running = True
        # Held while a conversational turn is in progress (listening,
        # thinking, replying). Background announcers — reminders, finished
        # Claude jobs — take it too, so they wait for a gap instead of
        # talking over JARVIS or into the open microphone.
        self._turn_lock = threading.Lock()

    # ------------------------------------------------------------------
    def say(self, text: str) -> None:
        print(f"\n  {self.cfg.assistant_name}: {text}\n")
        if not self.speaker:
            return
        if self.text_mode or not self.ears:
            self.speaker.say(text)
            return
        self._speak_interruptibly(text)

    def _speak_interruptibly(self, text: str) -> None:
        """Speak, but stop the instant the user tries to interrupt —
        a keypress in push mode, your voice in wake-word/always mode."""
        thread = threading.Thread(target=self.speaker.say, args=(text,), daemon=True)
        thread.start()
        mode = self.cfg.get("wake_word.mode", "openwakeword")
        while thread.is_alive():
            interrupted = (_key_pressed() if mode == "push"
                           else self.ears.speech_detected())
            if interrupted:
                print("  [interrupted]")
                self.speaker.stop()
                thread.join(timeout=1.0)
                return
            time.sleep(0.05)

    def confirm(self, tool_name: str, args: dict) -> bool:
        """Asked before anything destructive. Says what will happen, and
        needs a clear yes. An unclear answer gets asked once more, then
        counts as no, said out loud so a cancelled step is never a surprise."""
        action = describe_action(tool_name, args)
        if self.text_mode or not self.ears:
            print(f"\n  [confirm] {action}\n            {json.dumps(args)[:200]}")
            return bool(parse_yes_no(input("  Proceed? (y/n): ")))
        for attempt in range(2):
            self.say(f"That will {action}. Shall I go ahead?" if attempt == 0
                     else "Sorry, was that a yes or a no?")
            reply = self.ears.listen() or ""
            print(f"  [you] {reply}")
            answer = parse_yes_no(reply)
            if answer is not None:
                return answer
        self.say("I didn't catch a yes, so I'll leave it.")
        return False

    # ------------------------------------------------------------------
    def reminder_watcher(self) -> None:
        """Background thread — speaks reminders the moment they're due."""
        while self.running:
            try:
                for r in self.memory.due_reminders():
                    self.memory.complete_reminder(r["id"])
                    with self._turn_lock:
                        self.say(f"Reminder, {self.cfg.address_as}: {r['text']}")
            except Exception:
                pass
            time.sleep(15)

    def claude_job_watcher(self) -> None:
        """Background thread — announces Claude jobs as they finish."""
        from skills import claude_code
        while self.running:
            try:
                for job in claude_code.pop_finished():
                    with self._turn_lock:
                        self.announce_job(job)
            except Exception as e:
                print(f"  [claude watcher] {e}")
            time.sleep(3)

    def announce_job(self, job: dict) -> None:
        name = job["name"].replace("-", " ")
        addr = self.cfg.address_as
        if job["status"] == "done":
            shown = ""
            if job.get("visual"):
                try:
                    from skills.visuals import show_visual
                    html = Path(job["visual"]).read_text(encoding="utf-8",
                                                         errors="replace")
                    show_visual(html, title=f"JARVIS - {name}", name=job["name"])
                    shown = (f" Its visual is open on screen, saved as "
                             f"'{job['name']}'.")
                except Exception as e:
                    print(f"  [claude] couldn't open the visual: {e}")
            self.brain.add_note(f"Claude job #{job['id']} '{job['name']}' "
                                f"finished. Claude's summary: {job['result']}"
                                f"{shown} Its files are in {job['workdir']}.")
            self.say(f"{addr}, Claude has finished the {name}. {job['result']}")
        else:
            self.brain.add_note(f"Claude job #{job['id']} '{job['name']}' "
                                f"failed: {job['result']}")
            self.say(f"{addr}, the {name} job didn't work out. {job['result']}")

    # ------------------------------------------------------------------
    def handle(self, text: str) -> str:
        """Process one utterance. Returns 'continue', 'end' (conversation
        over: back to waiting for the wake word) or 'quit'."""
        clean = text.strip().lower().rstrip(".!?")
        if not clean:
            return "continue"
        intent = exit_intent(text)
        if intent == "quit" or (intent == "end" and self.text_mode):
            self.say(f"Powering down. Do call if you need me, {self.cfg.address_as}.")
            return "quit"
        if intent == "end":
            self.say(f"Standing by, {self.cfg.address_as}.")
            return "end"
        if clean in {"reset", "clear context", "forget this conversation"}:
            self.brain.reset()
            self.say("Context cleared.")
            return "continue"

        reply = self.brain.think(text)
        self.say(reply)
        return "continue"

    # ------------------------------------------------------------------
    def run_text(self) -> None:
        self.say(f"Good to see you, {self.cfg.user_name}. What do you need?")
        while self.running:
            try:
                text = input("  you > ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            with self._turn_lock:
                if self.handle(text) == "quit":
                    break

    def run_voice(self) -> None:
        print("  warming up the microphone...")
        self.ears.calibrate()
        self.ears.load_whisper()

        mode = self.cfg.get("wake_word.mode", "openwakeword")
        hint = {"openwakeword": "say 'hey Jarvis'",
                "push": "press ENTER",
                "always": "just start talking"}.get(mode, "")
        follow_up = bool(self.cfg.get("wake_word.follow_up", True))
        tail = " Keep talking after I reply and you won't need to say it again." \
            if follow_up and mode == "openwakeword" else ""
        print(f"\n  Listening. To get my attention, {hint}.{tail}  (Ctrl-C to quit)\n")

        self.say(f"Systems online. Good to see you, {self.cfg.user_name}.")

        while self.running:
            try:
                if not self.ears.wait_for_wake():
                    break
                keep_going = True
                first = True
                while keep_going:
                    with self._turn_lock:
                        print("  ● listening...")
                        if self.speaker:
                            self.speaker.stop()
                        text = self.ears.listen()
                        if not text:
                            if first:   # silence after a follow-up is normal
                                print("  (didn't catch anything; speak after "
                                      "'listening' appears)")
                            break  # gone quiet — back to waiting for the wake word
                        first = False
                        print(f"  [you] {text}")
                        outcome = self.handle(text)
                        if outcome == "quit":
                            return
                        if outcome == "end":
                            break   # back to waiting for the wake word / ENTER
                    keep_going = follow_up
            except KeyboardInterrupt:
                break
            except Exception as e:
                print(f"  [error] {e}")
                self.say("Something went wrong on my end. Try me again.")

    # ------------------------------------------------------------------
    def start(self) -> None:
        print(BANNER)
        threading.Thread(target=self.reminder_watcher, daemon=True).start()
        if "claude_code" in self.registry.loaded:
            threading.Thread(target=self.claude_job_watcher, daemon=True).start()
        try:
            if self.text_mode:
                self.run_text()
            else:
                self.run_voice()
        finally:
            self.running = False
            if self.ears:
                self.ears.close()
            print("\n  Jarvis offline.\n")


# ======================================================================
def _check_gemini(cfg: Config) -> bool:
    """Ask every model in the chain for one word, all at once. The only
    place you can see Google's side of things: which models are answering,
    which are busy right now, and which have been retired."""
    import time
    from concurrent.futures import ThreadPoolExecutor

    from google.genai import types

    from core import gemini

    llm = gemini.Gemini(cfg)

    def ping(model):
        t0 = time.monotonic()
        try:
            llm.client.models.generate_content(
                model=model, contents="Reply with the single word: ready",
                config=types.GenerateContentConfig(
                    automatic_function_calling=types.AutomaticFunctionCallingConfig(
                        disable=True),
                    thinking_config=types.ThinkingConfig(
                        thinking_level=types.ThinkingLevel.MINIMAL)))
            return model, None, time.monotonic() - t0
        except Exception as e:
            return model, e, time.monotonic() - t0

    models = cfg.models
    with ThreadPoolExecutor(max_workers=len(models)) as pool:
        results = list(pool.map(ping, models))

    for i, (model, err, secs) in enumerate(results):
        role = "main" if i == 0 else "backup"
        if err is None:
            print(f"    ok    {model:26s} answering in {secs:.1f}s ({role})")
            continue
        code = gemini.status_of(err)
        if "api key" in str(err).lower() or code in (401, 403):
            print(f"    MISSING Google rejected GEMINI_API_KEY: {gemini.short_error(err)}")
            return False
        if code == 404:
            print(f"    note  {model:26s} isn't offered to your key any more. "
                  f"Swap it for another in config.yaml.")
        elif gemini.is_transient(err):
            print(f"    note  {model:26s} busy right now "
                  f"({gemini.short_error(err).split(':')[0]}). "
                  f"JARVIS skips it until it recovers.")
        else:
            print(f"    note  {model:26s} {gemini.short_error(err)}")

    if not any(err is None for _, err, _ in results):
        print("    MISSING no Gemini model answered. Check the internet "
              "connection, or Google may be overloaded: try again in a few minutes.")
        return False
    if len(models) == 1:
        print("    note  no assistant.fallback_models set: if this one model "
              "gets busy, JARVIS can't answer at all.")
    return True


def _check_voice(cfg: Config) -> None:
    """The voice and the speech detector, live. Both fail in ways nothing
    else shows: an outdated edge-tts gets 403 from Microsoft and goes silent,
    and without the speech detector listening falls back to loudness."""
    import tempfile

    from core.voice_out import Speaker

    speaker = Speaker(cfg)
    base = Path(tempfile.gettempdir()) / "jarvis_setup_voice"
    try:
        out = speaker.render("Ready.", base)
        if out.suffix == ".wav":
            print("    note  Microsoft's online voice failed, so JARVIS will use "
                  "the Windows voice. Fix: pip install -U edge-tts")
        else:
            print(f"    ok    voice output: online voice ({cfg.get('voice.tts_voice')})")
        out.unlink(missing_ok=True)
    except Exception as e:
        print(f"    note  no voice available ({e}); replies will only be printed.")
    try:
        from core.voice_in import SileroStream

        SileroStream()
        print("    ok    speech detection: Silero VAD")
    except Exception as e:
        print(f"    note  Silero VAD unavailable ({e}); listening falls back to "
              f"a loudness threshold, which is less reliable.")


def _check_claude_code(cfg: Config) -> None:
    """Optional skill, so problems here are notes, not MISSING — JARVIS
    runs fine without it; only delegate_to_claude stops working."""
    import json
    import subprocess
    from datetime import datetime, timezone

    from skills import claude_code

    exe = claude_code.find_claude()
    if not exe:
        print("    note  Claude Code not found — big builds won't work. "
              "Install it, then run 'claude' once to sign in.")
        return
    print(f"    ok    Claude Code at {exe}")
    try:
        r = subprocess.run([exe, "auth", "status"], capture_output=True,
                           text=True, encoding="utf-8", errors="replace",
                           timeout=30, env=claude_code.clean_env())
        info = json.loads(r.stdout)
    except Exception as e:
        print(f"    note  couldn't read Claude Code's sign-in status: {e}")
        return
    if not info.get("loggedIn"):
        print("    note  Claude Code isn't signed in — run 'claude' in a "
              "terminal and log in.")
        return
    plan = info.get("subscriptionType") or info.get("authMethod") or "unknown"
    print(f"    ok    signed in ({plan} plan)")
    if cfg.secret("CLAUDE_CODE_OAUTH_TOKEN"):
        print("    ok    long-lived token (CLAUDE_CODE_OAUTH_TOKEN) in .env")
        return
    expires = info.get("loginExpiresAt")
    if expires:
        try:
            when = datetime.fromisoformat(expires.replace("Z", "+00:00"))
            days = (when - datetime.now(timezone.utc)).days
            print(f"    note  sign-in expires {when:%d %b %Y} ({days} days). "
                  f"For a one-year token run 'claude setup-token' and put "
                  f"it in .env as CLAUDE_CODE_OAUTH_TOKEN.")
        except ValueError:
            pass


def preflight() -> None:
    """--setup : tells you exactly what's missing before you try to run."""
    print(BANNER)
    ok = True

    print("  Checking Python packages...")
    required = {
        "google.genai": "the brain", "yaml": "config", "dotenv": "secrets",
        "sounddevice": "microphone", "numpy": "audio maths",
        "faster_whisper": "speech-to-text", "edge_tts": "voice output",
        "pygame": "audio playback", "openwakeword": "wake word",
        "psutil": "system stats", "requests": "web", "ddgs": "web search",
        "webview": "visual display windows",
    }
    for mod, why in required.items():
        try:
            __import__(mod)
            print(f"    ok    {mod:18s} ({why})")
        except ImportError:
            ok = False
            print(f"    MISSING {mod:16s} ({why})  ->  pip install -r requirements.txt")
        except Exception as e:
            # Installed, but the system library underneath is missing.
            # Most common: PortAudio, which sounddevice needs.
            ok = False
            print(f"    BROKEN  {mod:16s} ({why})  ->  {e}")
            if mod == "sounddevice":
                print("            Windows: usually already there — try "
                      "'pip install --force-reinstall sounddevice'")
                print("            macOS:   brew install portaudio")
                print("            Linux:   sudo apt install portaudio19-dev")

    print("\n  Checking configuration...")
    cfg = Config()

    has_key = bool(cfg.secret("GEMINI_API_KEY"))
    if has_key:
        print("    ok    GEMINI_API_KEY found")
    else:
        ok = False
        print("    MISSING GEMINI_API_KEY — copy .env.example to .env and add "
              "one from https://aistudio.google.com")

    if cfg.get("wake_word.mode") == "openwakeword":
        print("    note  openWakeWord auto-downloads its pretrained model "
              "(a few MB) on first run — needs internet once.")

    if has_key:
        print("\n  Checking Gemini models (live, one word each)...")
        try:
            ok = _check_gemini(cfg) and ok
        except Exception as e:
            print(f"    note  couldn't run the live model check: {e}")

    if cfg.skill_enabled("claude_code"):
        print("\n  Checking Claude Code (big builds, on your Claude plan)...")
        _check_claude_code(cfg)

    print("\n  Checking audio devices...")
    try:
        import sounddevice as sd

        ins = [d for d in sd.query_devices() if d["max_input_channels"] > 0]
        print(f"    ok    {len(ins)} microphone(s) detected"
              if ins else "    MISSING no microphone detected")
    except Exception as e:
        print(f"    note  couldn't query audio devices: {e}")
    _check_voice(cfg)

    print("\n  Checking skills...")
    mem = Memory(cfg.data_dir / "jarvis.db")
    reg = Registry(cfg, mem)
    loaded = reg.load_all()
    print(f"    ok    {len(reg.names())} tools across: {', '.join(loaded)}")

    print("\n  " + ("All set. Run:  python jarvis.py" if ok
                    else "Fix the items marked MISSING above, then re-run --setup."))


def main() -> None:
    ap = argparse.ArgumentParser(description="JARVIS personal assistant")
    ap.add_argument("--text", action="store_true", help="type instead of talk")
    ap.add_argument("--setup", action="store_true", help="check the installation")
    ap.add_argument("--say", type=str, default="", help="run one command and exit")
    args = ap.parse_args()

    if args.setup:
        preflight()
        return

    def _run() -> None:
        j = Jarvis(text_mode=args.text or bool(args.say))
        if args.say:
            j.say(j.brain.think(args.say))
            # A one-shot that started a Claude job would otherwise exit and
            # orphan it — wait, then announce, like the live watcher would.
            if "claude_code" in j.registry.loaded:
                from skills import claude_code
                if claude_code.running_jobs():
                    print("  [claude] waiting for the background job to finish...")
                    claude_code.wait_for_jobs(
                        float(j.cfg.get("claude_code.timeout_minutes", 20)) * 60 + 30)
                    for job in claude_code.pop_finished():
                        j.announce_job(job)
        else:
            j.start()
        # Let the process exit — close the hidden placeholder and any
        # visual windows still open, so webview.start() below returns.
        import webview
        for w in list(webview.windows):
            w.destroy()

    # show_visual (skills/visuals.py) needs pywebview's event loop running
    # on the main thread for the *whole* app lifetime, not just when a
    # visual is actually requested — pywebview refuses to run on anything
    # but the main thread, and refuses to start with zero windows. So: a
    # hidden placeholder window first, then all of JARVIS's real logic runs
    # in the background thread pywebview hands us via `func=`.
    import webview
    webview.create_window("jarvis-hidden", html="<html></html>", hidden=True)
    webview.start(func=_run)


if __name__ == "__main__":
    main()
