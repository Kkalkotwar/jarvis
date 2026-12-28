"""Learning about the owner, quietly.

When a conversation ends, what they said about themselves goes in one small
request to the everyday Google model, which picks out at most three lasting
facts. Everything happens on a background thread: nobody waits for it.

What goes in is the owner's own words only: never JARVIS's replies, a web
page, an email or a file, and with a voiceprint only turns in the owner's
voice (core/speaker.py). A conversation that says nothing about them costs
nothing. Passwords, codes and card numbers are never sent; health and money
are never kept (the remember tool is there for when they ask).

Learned facts are of the kind "learned": they go with a request only when
its words match (Memory.related), never with every request, so prompts
don't grow. Never the second service: this is about the user."""

from __future__ import annotations

import json
import re
import threading
from datetime import datetime

from core.cache import content_words
from core.language import is_language_preference

MAX_FACTS = 3               # from one conversation
MAX_CHARS = 4000            # of the owner's words in one request, the newest
_PENDING, _TODAY = "learn_pending", "learned_today"

# Questions and orders with an "I" in them that say nothing about it.
_ASKING = re.compile(
    r"\b(?:can|could|may|should|shall|do|did|does|will|would|am|have|what|how|when|where|why|if|"
    r"are|were|was)(?:n't)? (?:i|we)\b|"
    r"\b(?:i|we)(?:'d| would)? (?:want|need|like) (?:you|it|this|that|to (?:see|know|open|hear))\b|"
    r"\bi (?:said|told you|asked|mean|meant|guess|think so|see)\b", re.I)
_ABOUT = re.compile(
    r"\b(?:i|we)(?:'m|'ve|'d|'ll|'re)?\b|"
    r"\b(?:my|our)\b[^.?!]{0,40}\b(?:is|are|was|were|has|have|had|likes?|loves?|hates?|lives?|"
    r"works?|starts?|called|named|studies|wants)\b", re.I)
# Never sent, never kept.
_SECRET = re.compile(
    r"\b(?:pass ?words?|pass ?codes?|pass ?phrases?|pin|otp|cvv|log ?in|api keys?|secret keys?|tokens?|"
    r"aadhaa?r|pan (?:card|number)|passport|licen[cs]e number|account number|card number|"
    r"credit card|debit card|ifsc|upi)\b|(?:\d[ -]?){6,}", re.I)
# Never kept unless asked for with "remember".
_PRIVATE = re.compile(
    r"\b(?:health|doctor|hospital|diagnos\w*|disease|illness|medicines?|medication|pills?|surgery|"
    r"therap\w+|depress\w*|anxi\w+|pregnan\w*|diabet\w*|cancer|asthma|blood pressure|"
    r"salary|earns?|income|loans?|debts?|bank|mortgage|savings|lakhs?|crores?|rupees|dollars|"
    r"divorc\w*|affair)\b|[₹$€£]", re.I)

_RULES = """From what {user} said to their assistant, pick lasting facts about them worth \
knowing months from now: preferences, who their family and friends are, work, projects with their dates, \
goals, routines. At most {n}, often none.
Leave out: one-off requests, moods, today's plans, anything you'd have to guess, passwords, numbers of \
cards or IDs, health, money, and anything intimate about other people.
Each fact is one short sentence without their name ("Prefers tea to coffee."), topic one or two words. \
If it changes a fact already known, give that fact's number in "replaces" and write the whole fact again with \
the change, else 0. Don't repeat known facts.
Reply with JSON only: [{{"topic": "...", "fact": "...", "replaces": 0}}] or []."""


def worth_sending(text: str) -> bool:
    """Whether these words say something about the speaker (and no secret)."""
    text = (text or "").replace("’", "'")
    return not _SECRET.search(text) and bool(_ABOUT.search(_ASKING.sub(" ", text)))


def _stems(text: str) -> set[str]:
    return {w[:5] for w in content_words(text) if len(w) > 2}


class Learner:
    def __init__(self, cfg, memory, llm=None, has_voiceprint: bool = False):
        self.cfg, self.memory, self._llm = cfg, memory, llm
        self.has_voiceprint = has_voiceprint
        self._turns: list[tuple[str, object]] = []
        self._lock = threading.Lock()           # one conversation at a time

    def heard(self, text: str, verdict=None) -> None:
        """A request just made. `verdict`: whose voice it was (a future of a
        speaker.Verdict), needed once there's a voiceprint."""
        if worth_sending(text) and (verdict is not None or not self.has_voiceprint):
            self._turns.append((text.strip(), verdict if self.has_voiceprint else None))

    def forget(self) -> None:
        """"Forget this conversation"."""
        self._turns = []

    def conversation_over(self) -> threading.Thread | None:
        """Learn from it in the background. None: nothing to learn from."""
        turns, self._turns = self._turns, []
        if not turns and not self._pending():
            return None
        worker = threading.Thread(target=self._learn, args=(turns,), daemon=True, name="learn")
        worker.start()
        return worker

    def catch_up(self, after: float = 45.0) -> None:
        """Soon after start-up: what was left over from last time."""
        if self._pending():
            timer = threading.Timer(after, self._learn, args=([],))
            timer.daemon = True
            timer.start()

    def close(self) -> None:
        """Shutting down: keep what was said for the next time."""
        turns, self._turns = self._turns, []
        self._keep(self._pending() + self._owners(turns))

    # ------------------------------------------------------------------
    def _owners(self, turns) -> list[str]:
        """The turns in the owner's voice."""
        out = []
        for text, verdict in turns:
            try:
                if verdict is None or verdict.result(timeout=2).who == "you":
                    out.append(text)
            except Exception:
                pass
        return out

    def _pending(self) -> list[str]:
        try:
            return list(json.loads(self.memory.get_state(_PENDING) or "[]"))
        except Exception:
            return []

    def _keep(self, turns: list[str]) -> None:
        """What's still to be learned from, the newest that fit."""
        kept, room = [], MAX_CHARS
        for t in reversed(turns):
            room -= len(t)
            if room < 0:
                break
            kept.insert(0, t)
        value = json.dumps(kept) if kept else ""
        if value != (self.memory.get_state(_PENDING) or ""):
            self.memory.set_state(_PENDING, value)

    def _used_today(self) -> int:
        day, _, n = (self.memory.get_state(_TODAY) or "").partition(" ")
        return int(n) if day == f"{datetime.now():%Y-%m-%d}" and n.isdigit() else 0

    def _learn(self, turns) -> None:
        with self._lock:
            try:
                said = self._pending() + self._owners(turns)
                self._keep(said)                # Google busy, or JARVIS closed: not lost
                said = self._pending()
                used = self._used_today()
                if not said or used >= int(self.cfg.get("learning.per_day", 10)):
                    return
                known = [r for r in self.memory.recall(" ".join(said), 8)
                         if r["kind"] in ("user", "learned")]
                answer = self._ask(said, known)
                self.memory.set_state(_TODAY, f"{datetime.now():%Y-%m-%d} {used + 1}")
                self._keep([])
                for f in self._worth_keeping(answer, said):
                    ids = {r["id"] for r in known}
                    old = f.get("replaces") if f.get("replaces") in ids else 0
                    if self.memory.learn(str(f.get("topic") or "about them")[:30], f["fact"], old):
                        print("   [memory] learned something about you (ask: what have you "
                              "learned about me?)")
            except Exception as e:              # it must never cost anything
                print(f"   [memory] nothing learned: {type(e).__name__}")

    def _ask(self, said: list[str], known: list[dict]) -> str:
        from google.genai import types

        from core import gemini
        llm = self._llm or gemini.shared(self.cfg)
        text = ("Already known:\n" + ("\n".join(f"{r['id']}. {r['fact']}" for r in known) or "nothing")
                + "\n\nThey said:\n" + "\n".join(f"- {t}" for t in said))
        response, _model = llm.generate(
            [types.Content(role="user", parts=[types.Part(text=text)])],
            types.GenerateContentConfig(
                system_instruction=_RULES.format(user=self.cfg.user_name, n=MAX_FACTS),
                response_mime_type="application/json", max_output_tokens=300,
                # Without it the SDK prints a warning into the console.
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
                thinking_config=types.ThinkingConfig(thinking_level=types.ThinkingLevel.MINIMAL)))
        return response.text or ""

    @staticmethod
    def _worth_keeping(answer: str, said: list[str]) -> list[dict]:
        """The facts that may be kept: well formed, nothing secret or
        private, and about something they really said."""
        try:
            found = json.loads(answer[answer.index("["):answer.rindex("]") + 1])
        except ValueError:
            return []
        words, out = _stems(" ".join(said)), []
        for f in found if isinstance(found, list) else []:
            fact = " ".join(str(f.get("fact") or "").split()) if isinstance(f, dict) else ""
            about = f"{f.get('topic')} {fact}" if fact else ""
            if (fact and len(fact) <= 160 and not _SECRET.search(about) and not _PRIVATE.search(about)
                    and not is_language_preference(fact) and _stems(fact) & words):
                out.append({**f, "fact": fact})
        return out[:MAX_FACTS]
