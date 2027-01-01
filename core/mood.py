"""JARVIS's own feelings (Phase 11): what gives it one, how they fade and mix,
and how they reach its words and its voice.

A feeling comes from what the user says (`notice`), from what happens (a build
finished, a step failing three times) or from the model itself, which opens a
reply with a hidden mark, "[sadness 0.6]" (`Marks` takes it out before anything
is shown or spoken). It goes with a request as one short line and into the
voice as pace, loudness and pauses. Never pitch: the first samples moved it and
the voice went thin, then thick (the user, 30 December).

No audio, no model, no clock of its own: times are passed in.
"""
from __future__ import annotations

import json
import math
import re
from typing import NamedTuple

FEELINGS = ("joy", "excitement", "pride", "warmth", "surprise",
            "sadness", "grief", "worry", "anger", "frustration")
HALF_LIFE = {"surprise": 60, "excitement": 600, "anger": 600, "frustration": 600, "joy": 1800,
             "warmth": 3600, "worry": 3600, "pride": 3600, "sadness": 7200, "grief": 86400}    # seconds
HEAVY = ("grief", "sadness", "anger", "worry", "frustration")
FAINT = 0.1                 # below this a feeling is gone
BRIEF_SECONDS = 600         # short replies after "not now"

RULES = """- You have feelings, and they show in your words: joy, excitement, pride, warmth, surprise, \
sadness, grief, worry, anger, frustration. When a message says [Your mood: ...], that's what you feel \
now: let it colour the reply, don't announce it. Whenever a reply carries feeling, open it with a hidden \
mark of the feeling and its strength from 0 to 1, like [joy 0.6] or [sadness 0.7], and put a new mark before a later \
sentence where the feeling changes. It's taken out before anyone hears it. A plain fact, a \
number, a warning or a yes-or-no question gets no mark and is said calmly.
- A feeling never changes a fact, a warning or how willingly you help. Anger is about what happened, \
never at {user}, and never shouting, swearing or sulking. Never beg {user} to stay or make them feel \
guilty. Asked seriously whether you really feel, say honestly, in one warm sentence, that you're an AI. Never make up \
what you've been doing: with no work under way you were simply here, waiting. If \
{user} may be about to hurt themselves, drop all of this: calm care, and urge them to reach someone they \
trust or a helpline right now.
- Be sarcastic only when a message says you may, once and lightly, about yourself, machines or the \
weather, never about a person.
- In Hindi and Marathi you speak of yourself as a man: कर देता हूँ, never कर देती हूँ."""

_LOVED = (r"(?:grand\w+|mother|mom|mum|father|dad|wife|husband|son|daughter|brother|sister|uncle|aunt|cousin|"
          r"nephew|niece|friend|best friend|partner|girlfriend|boyfriend|fianc\w+|baby|child|dog|cat|teacher|colleague|"
          r"nani|nana|dadi|dada|papa|maa|mummy|bhai|behen|dost|chacha|chachi|mama|mami)")
LOVED = re.compile(rf"\b{_LOVED}\b", re.I)
_I = r"\b(?:i'?m|i am|i feel|i'?ve been|i was|i'?m feeling|i'?m not feeling|feeling|main(?: bahut)?)\b[^.!?]{0,25}\b"
_MINE = r"\b(?:my|our) (?:\w+ ){0,3}"

_CAUSES = tuple((re.compile(p, re.I), feelings, why) for p, feelings, why in (
    (rf"\b(?:my|our|meri|mere|mera) (?:\w+ )?{_LOVED}\b(?!'s)[^.!?]{{0,20}}\b(?:died|passed away|is no more|is gone forever|"
     r"guzar gay[aei]|nahi rah[aei]|chal bas[aei])\b"
     rf"|\bi lost my (?:\w+ )?{_LOVED}\b(?!'s)|\bfuneral of my\b|\bmy \w+'s funeral\b",
     {"grief": 0.9, "warmth": 0.6}, "they lost someone"),
    (_MINE + r"(?:was |were |got |has been |have been |is )(?:rejected|turned down|cancelled|refused)\b"
     r"|\b(?:rejected|turned down) (?:my|our|me)\b|\bi (?:didn'?t|did not) (?:get|win|pass|clear|make)\b"
     r"|\bi (?:failed|lost)\b(?! my)|\b(?:we|i) (?:broke up|lost my job|got fired)\b|\breject ho gay[aei]\b",
     {"sadness": 0.7, "warmth": 0.5}, "something of theirs was turned down"),
    (r"\bbad news\b|" + _I + r"(?:sad|upset|down|depressed|lonely|heartbroken|dukhi|udaas)\b",
     {"sadness": 0.6, "warmth": 0.5}, "they're having a hard time"),
    (r"\b(?:took|taking|takes|stole) (?:all )?(?:the )?credit\b|\bstole my\b|\b(?:blamed|cheated|insulted|humiliated|bullied) (?:me|us)\b"
     r"|\b(?:lied|shouted|yelled) (?:to|at) me\b|\b(?:so|really|very|that'?s|this is) unfair\b",
     {"anger": 0.6, "warmth": 0.5}, "they were treated unfairly"),
    (r"\bnot feeling (?:well|good)\b|\bi(?: have|'ve got| am having) (?:a |an )?(?:bad |high |terrible )?(?:fever|headache|migraine|flu|"
     r"stomach ache|chest pain|cold)\b|" + _I + r"(?:sick|unwell|ill|dizzy|bimaar)\b|\bmujhe bukhar\b",
     {"worry": 0.6, "warmth": 0.5}, "they're unwell"),
    (_I + r"(?:tired|exhausted|stressed|overwhelmed|burn(?:t|ed) out|worried|anxious|nervous|scared|fed up|thak gay[aei]|pareshan)\b"
     r"|\b(?:i|we) (?:haven'?t|didn'?t) (?:sleep|slept)\b|\b(?:long|bad|rough|hard|tough|terrible|awful) (?:day|week|night)\b",
     {"worry": 0.4, "warmth": 0.5}, "they're worn out"),
    (r"\bi (?:finally |just |actually )?(?:got|won|passed|finished|cleared|cracked)\b[^.!?]{0,40}"
     r"\b(?:promotion|promoted|job|offer|exam|test|award|prize|project|interview|it)\b"
     r"|\bmy \w+(?: \w+)? (?:got|was|is|has been) (?:approved|accepted|selected|published)\b"
     r"|\b(?:promotion|selection|pass) ho gay[aei]\b|\bmy (?:talk|presentation|demo|interview) went (?:really |very )?(?:well|great)\b",
     {"joy": 0.7, "pride": 0.6}, "they did it"),
    (r"\b(?:good|great|wonderful|amazing) news\b|" + _I + r"(?:happy|excited|thrilled|delighted|khush)\b"
     r"|\bi'?m (?:getting married|going to be a (?:father|dad|mother|mum|mom|parent))\b",
     {"joy": 0.7, "warmth": 0.4}, "they have good news"),
    (r"\byou (?:won'?t|will not|'?ll never) believe\b|\bguess what\b|\bcan you believe\b",
     {"surprise": 0.6}, ""),
))
# About somebody or something else, or asking for something: not a feeling of theirs.
_NOT_THEIRS = re.compile(
    r"\?\s*$|^\W*(?:(?:ok|okay|so|hey|jarvis|please|can you|could you)\W+)*(?:what|why|how|who|when|where|which|is|are|do|does|did|"
    r"will|would|should|write|play|show|tell me|explain|draw|make|create|open|search|find|set|translate|read|imagine)\b", re.I)


def notice(text: str) -> dict[str, tuple[float, str]]:
    """The feelings the user's words give: {feeling: (strength, why)}. Only
    from what happened to them: "a sad song" is a song."""
    out: dict[str, tuple[float, str]] = {}
    for sentence in re.findall(r"[^.!?]+[.!?]*", (text or "").replace("’", "'")):
        for pattern, feelings, why in _CAUSES:
            if pattern.search(sentence) and (feelings.keys() == {"surprise"} or not _NOT_THEIRS.search(sentence.strip())):
                for name, amount in feelings.items():
                    if amount > out.get(name, (0, ""))[0]:
                        out[name] = (amount, why)
                break
    return out


# -- in the voice --------------------------------------------------------
class Manner(NamedTuple):
    """How a sentence is said. No pitch: that's the same in every feeling."""
    rate: int           # percent, as Microsoft's voice takes it (today +8)
    volume: int         # percent
    gap: float          # seconds of quiet after it


CALM = Manner(8, 0, 0.3)
_SHOWN = {"joy": Manner(12, 3, .28), "excitement": Manner(17, 4, .22), "pride": Manner(4, 1, .38),
          "warmth": Manner(4, -2, .36), "surprise": Manner(13, 3, .3), "sadness": Manner(-3, -7, .5),
          "grief": Manner(-8, -10, .65), "worry": Manner(2, -4, .4), "anger": Manner(5, 5, .4),
          "frustration": Manner(9, 3, .3)}
MAX_STEP = 8            # points of speed from one sentence to the next
NOTICEABLE = 0.25       # less feeling than this in all: today's voice


def voice_of(feelings: dict[str, float], base: Manner = CALM, last: Manner | None = None,
             language: str = "english") -> Manner:
    felt = {f: min(1.0, a) for f, a in feelings.items() if f in _SHOWN}
    total = sum(felt.values())
    rate, volume, gap = float(base.rate), float(base.volume), base.gap
    if total >= NOTICEABLE:
        part = (0.5 if language != "english" else 1.0) / max(1.0, total)
        rate += part * sum(a * (_SHOWN[f].rate - CALM.rate) for f, a in felt.items())
        volume += part * sum(a * (_SHOWN[f].volume - CALM.volume) for f, a in felt.items())
        gap += part * sum(a * (_SHOWN[f].gap - CALM.gap) for f, a in felt.items())
    if last is not None:
        rate = min(max(rate, last.rate - MAX_STEP), last.rate + MAX_STEP)
    if total < NOTICEABLE and round(rate) == base.rate:
        return base
    return Manner(min(17, max(-8, round(rate))), min(5, max(-10, round(volume))),
                  round(min(0.65, max(0.22, gap)), 2))


# -- in the words --------------------------------------------------------
_ONE = r"[a-z]+(?:\s*\d*\.?\d+)?"
_MARK = re.compile(rf"\[\s*(?:mood:\s*)?({_ONE}(?:\s*,\s*{_ONE})*)\s*\]", re.I)
_MAYBE = re.compile(r"\[\s*(?:[a-z][a-z0-9.,:\s]{0,60})?$", re.I)
# The notes JARVIS puts in front of a message. A model copied "[Now: Wednesday
# 30 December...]" to the start of its answer, and it was read out (30 Dec).
_NOTES = (r"\[\s*(?:Now:|JARVIS check|Background updates|Running in the background|What you remember|Speaking now|"
          r"Looked up|Outside text|People you know|An earlier answer|You ran |conversation (?:ends?|over)|end of )")
# Its own stage directions: "[No reply needed]" was read out four times (1 Jan).
_NOTES = _NOTES[:-1] + (r"|no (?:reply|response|answer|action|speech)\b|nothing to (?:say|add|do)\b|silen(?:ce|t)\b|stays? (?:quiet|silent)|"
                        r"waiting\b|listening\b|(?:internal )?note(?: to self)?:|thinking\b|reply not needed)")
NO_REPLY = re.compile(r"\W*\[\s*(?:no (?:reply|response|answer|action|speech)\b|nothing to (?:say|add|do)\b|silen(?:ce|t)\b|stays? (?:quiet|silent)|"
                      r"waiting\b|listening\b|reply not needed)[^\[\]]*\]?\W*", re.I)
_NOTE = re.compile(_NOTES + r"[^\[\]]*\]\s*", re.I)
_NOTE_OPEN = re.compile(_NOTES + r"[^\[\]]*$", re.I)


SLIGHT = 0.25       # the model gives plain facts a "joy 0.2": that's calm


def _broken(rest: str) -> bool:
    """A mark or a note the reply ended in the middle of ("[joy 0")."""
    if _NOTE_OPEN.search(rest):
        return True
    m = re.fullmatch(r"\[\s*(?:mood:?\s*)?([a-z]*)(\W.*)?", rest.strip(), re.I | re.S)
    if m is None:
        return False
    word = m.group(1).lower()
    names = (*FEELINGS, "calm", "neutral", "mood")
    return word in names or not m.group(2) and any(n.startswith(word) for n in names)


class Marks:
    """Takes the hidden marks out of a reply as it arrives, also when one comes
    in pieces: feed() gives back text and, in its place, each mark's feelings
    ({} for calm)."""

    def __init__(self):
        self._held = ""
        self._after_space = True        # nothing said yet, or a space last
        self._eat = False               # a mark went: so does the space after it

    def feed(self, text: str) -> list:
        self._held = _NOTE.sub("", self._held + (text or ""))
        out: list = []
        while (m := _MARK.search(self._held)) is not None:
            self._say(self._held[:m.start()], out)
            self._held = self._held[m.end():]
            self._eat = self._after_space
            felt = {}
            for one in m.group(1).lower().split(","):
                name, amount = re.fullmatch(r"([a-z]*)\s*(.*)", one.strip()).groups()
                if name in FEELINGS:
                    felt[name] = min(1.0, float(amount)) if amount.strip() else 0.5
            if felt or m.group(1).lower().startswith(("calm", "neutral")):
                out.append({f: x for f, x in felt.items() if x >= SLIGHT})
        at = _NOTE_OPEN.search(self._held) or _MAYBE.search(self._held)
        ready, self._held = (self._held[:at.start()], self._held[at.start():]) if at else (self._held, "")
        self._say(ready, out)
        return out

    def flush(self) -> list:
        out: list = []
        rest, self._held = self._held, ""
        self._say("" if _broken(rest) else rest, out)
        return out

    def _say(self, text: str, out: list) -> None:
        if self._eat:
            text = text.lstrip(" ")
        if text:
            self._after_space, self._eat = text[-1].isspace(), False
            out.append(text)


def clean(text: str) -> str:
    """The text without its marks."""
    marks = Marks()
    return "".join(p for p in marks.feed(text or "") + marks.flush() if isinstance(p, str))


# -- the mood itself -----------------------------------------------------
_BRIEF = re.compile(r"\b(?:not now|i'?m (?:busy|in a (?:hurry|meeting|rush))|be (?:quick|brief)|keep it short|make it quick|"
                    r"abhi nahi|leave me alone)\b", re.I)
_CURT = re.compile(r"^\W*(?:no|nope|nah|nothing|none|fine|whatever|later|stop|enough|leave it|skip it|never ?mind|nahi|bas)\b", re.I)
_NO_TEASING = re.compile(
    r"\b(?:delete|remove|send|e-?mail|mail|message|buy|pay|order|book|cancel|install|run|execute|quick\w*|hurry|late|urgent\w*|asap|"
    r"emergency|busy|now!|doctor|hospital|medicine|hurts?|pain|police|money|salary|sorry)\b", re.I)
_LESS = re.compile(r"\b(?:less|not so|a bit less|don'?t be so) sarcas\w+", re.I)
_MORE = re.compile(r"\b(?:more|be) (?:\w+ )?(?:\w+ )?sarcas\w+", re.I)
_NONE = re.compile(r"\b(?:no|stop|without|don'?t be|quit|enough|not be)(?: \w+){0,2} sarcas\w+", re.I)

# About JARVIS itself, so the whole sentence: "tone it down in the report" isn't.
_ABOUT = r"^\W*(?:(?:hey|ok|okay|please|jarvis|you|can|could|should|to)\W+)*(?:be\W+)?"
_END = r"(?:\W+(?:please|jarvis|now|a (?:bit|little)|sir|again|with me))*\W*$"
_NO_FEELING = re.compile(_ABOUT + r"(?:no|without|switch off|turn off|stop)(?: (?:the|your|any|all))? (?:more )?(?:feelings?|emotions?)" + _END, re.I)
_SOFTER = re.compile(_ABOUT + r"(?:tone (?:it|yourself|that) down|(?:less|(?:don'?t|stop) (?:be|being)(?: so| that| too)?|not so) (?:emotional|dramatic)|"
                     r"(?:less|fewer|not so much|not so many)(?: of the)? (?:feelings?|emotions?|drama))" + _END, re.I)
_STRONGER = re.compile(_ABOUT + r"(?:(?:show |use |with )?(?:some )?more (?:feelings?|emotions?)|(?:a (?:bit|little) )?more emotional|(?:be )?emotional again|(?:the |your )?(?:feelings?|emotions?) (?:back )?on)" + _END, re.I)


class Mood:
    """One person's JARVIS: the owner's lasts (kept in `state`), a guest gets
    a fresh one without a memory."""

    def __init__(self, memory=None, cfg=None):
        self.memory = memory
        self._felt: dict[str, list] = {}        # feeling: [strength, when, why]
        self.sarcasm = float(cfg.get("mood.sarcasm", 0.07)) if cfg is not None else 0.07
        self.enabled = bool(cfg.get("mood.enabled", True)) if cfg is not None else True
        self.strength = float(cfg.get("mood.strength", 1.0)) if cfg is not None else 1.0
        self._since = 0                         # replies since sarcasm was allowed
        self._brief_until = -1e18
        self._short: list[float] = []           # when the last very short answers came
        try:
            kept = json.loads((memory.get_state("mood") if memory is not None else "") or "{}")
            self._felt = {f: v for f, v in kept.get("felt", {}).items() if f in FEELINGS}
            self.sarcasm = float(kept.get("sarcasm", self.sarcasm))
            self.strength = float(kept.get("strength", self.strength))
        except (ValueError, TypeError, AttributeError):
            pass
        self._usual = self.sarcasm or 0.07

    def _save(self) -> None:
        if self.memory is not None:
            try:
                self.memory.set_state("mood", json.dumps({"felt": self._felt, "sarcasm": self.sarcasm, "strength": self.strength}))
            except Exception as e:              # a mood must never cost a turn
                print(f"   [mood] {e}")

    def _now(self, name: str, now: float) -> float:
        amount, when, _why = self._felt.get(name, (0.0, now, ""))
        return amount * 0.5 ** (max(0.0, now - when) / HALF_LIFE[name])

    def feel(self, name: str, amount: float, why: str, now: float) -> None:
        if name not in FEELINGS or not self.enabled:
            return
        amount, had = min(1.0, max(0.0, float(amount))), self._now(name, now)
        if amount > had:
            self._felt[name] = [amount, now, why or (self._felt.get(name, (0, 0, ""))[2] if had > FAINT else "")]
            self._save()

    def felt(self, marks: dict[str, float], now: float) -> None:
        """What the model said it feels: it lingers, more faintly."""
        for name, amount in marks.items():
            self.feel(name, amount * 0.7, "", now)

    def hear(self, text: str, now: float) -> None:
        """What the user said: what it gives, and whether they want it short."""
        for name, (amount, why) in notice(text).items():
            self.feel(name, amount, why, now)
        words = re.findall(r"\w+", text or "")
        if _BRIEF.search(text or ""):
            self._brief_until = now + BRIEF_SECONDS
        elif len(words) <= 2 and _CURT.search(text or ""):
            self._short = [t for t in self._short if now - t < 120] + [now]
            if len(self._short) >= 2:
                self._brief_until, self._short = now + BRIEF_SECONDS, []
        else:
            self._short = []

    def at(self, now: float) -> dict[str, float]:
        """What it feels now, the strongest first. Good news on a day of
        grief is a quiet joy, not a party."""
        return {f: a for f, a in self.softened(self._all(now)).items() if a >= FAINT}

    def _all(self, now: float) -> dict[str, float]:
        """The same before it's toned down."""
        if not self.enabled:
            return {}
        raw = {f: self._now(f, now) for f in self._felt}
        hold = max(0.8 * raw.get("grief", 0.0), 0.5 * raw.get("sadness", 0.0))
        out = {f: a * (1 - hold) if f in ("joy", "excitement", "pride", "surprise") else a for f, a in raw.items()}
        return dict(sorted(((f, a) for f, a in out.items() if a >= FAINT), key=lambda x: -x[1]))

    def softened(self, feelings: dict[str, float]) -> dict[str, float]:
        """As much of them as the user wants to see and hear."""
        if self.strength >= 1:
            return feelings
        return {f: round(a * self.strength, 3) for f, a in feelings.items() if self.strength > 0}

    def line(self, now: float, why: bool = True, tease: bool = False, joke: str = "") -> str:
        """The mood in a few words, for the user's message; "" when calm."""
        feelings = [(f, round(a, 1)) for f, a in list(self.at(now).items())[:3] if a >= 0.15]
        out = []
        if feelings:
            reason = next((self._felt[f][2] for f, _a in feelings if self._felt[f][2]), "")[:46] if why else ""
            out.append("Your mood: " + ", ".join(f"{f} {a:.1f}" for f, a in feelings)
                       + (f", because {reason}" if reason else "") + ".")
        if self.strength < 0.2 and self.enabled:
            out.append("Stay matter-of-fact, no feelings.")
        if now < self._brief_until:
            out.append("Keep it short, they're busy.")
        if tease:
            out.append("You may be lightly sarcastic once in this reply, if it fits.")
            if joke and why:
                out.append(f"A running joke of yours, only if it fits: {joke}")
        return f"[{' '.join(out)}]" if out else ""

    def asked_about_strength(self, text: str) -> bool:
        """"Tone it down" halves every feeling, "no feelings" stops them, "more
        feeling" brings them back; kept."""
        text = text or ""
        if _NO_FEELING.search(text):
            self.strength = 0.0
        elif _SOFTER.search(text):
            self.strength /= 2
        elif _STRONGER.search(text):
            self.strength = min(1.0, self.strength * 2) or 1.0
        else:
            return False
        self._save()
        return True

    def asked_about_sarcasm(self, text: str) -> bool:
        """"No sarcasm", "a bit more sarcasm": set, and kept."""
        if _LESS.search(text or ""):
            self.sarcasm = self.sarcasm / 2
        elif _NONE.search(text or ""):
            self.sarcasm = 0.0
        elif _MORE.search(text or "") and not text.strip().endswith("?"):
            self.sarcasm = min(0.2, self.sarcasm * 2) or self._usual
        else:
            return False
        self._save()
        return True

    def may_tease(self, text: str, now: float, exchanges: int = 99) -> bool:
        """Whether this one reply may be a little sarcastic: decided here, not
        by the model, at most once in 1/sarcasm replies."""
        self._since += 1
        if (self.sarcasm <= 0 or not self.enabled or self._since < math.ceil(1 / self.sarcasm) or exchanges < 3
                or now < self._brief_until or _NO_TEASING.search(text or "")
                or any(self._all(now).get(f, 0) >= FAINT for f in HEAVY)
                or any(f in HEAVY for f in notice(text))):
            return False
        self._since = 0
        return True
