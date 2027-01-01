"""Who is being answered, and what a guest may have (Phase 11).

The voice check says whose voice it was (core/speaker.py). From that `Room`
decides, before anything is sent to a model, whether the request is the
owner's or a guest's. A guest's request never holds a closed tool, a memory or
a word of the owner's conversation, so no clever question can get one out, and
`refuse` stops a closed tool in code should a model ask for it all the same.

No audio, no model, no clock of its own: times are passed in.
"""
from __future__ import annotations

import ipaddress
import re
from urllib.parse import urlsplit

from core import likely

# All a guest gets. A new tool is closed until it's added here.
GUEST_TOOLS = frozenset({
    "get_weather", "current_time", "web_search", "get_news", "read_webpage", "define_word", "where_is",
    "search_papers", "calculate", "solve_carefully", "set_reply_language", "guest_open",
})
GUEST_ONLY = frozenset({"guest_open"})      # the owner has open_url: their own browser

REFUSAL = "That one's private, I'm afraid. I can chat, look something up, or open a website."
SAY_AGAIN = "To be sure it's you, say that again with a few more words."

# Words that need the owner: something private, or something done to this
# computer. In English, and as Whisper writes spoken Hindi. Only used for a voice
# that might be the owner's, to ask them to say it again rather than refuse
# them their own things; what a guest can't have is decided by GUEST_TOOLS.
_NEEDS_OWNER = re.compile(
    r"\b(?:calend[ae]rs?|meetings?|appointments?|agenda|(?:my|the) schedule|e-?mails?|mails?|inbox|gmail|"
    r"messages?|remind\w*|alarms?|to-?do|my (?:day|tasks?|notes?|photos?|pictures?|files?|documents?|project\w*|password\w*|bank\w*|"
    r"birthday|name|family|contacts?)|files?|folders?|documents?|desktop|downloads?|screen ?shots?|volume|battery|"
    r"remember\w*|did i (?:tell|say|ask)|(?:know|learned) about me|"
    r"brief me|briefing|delete|build me|lock|shut ?down|restart|type|"
    r"open (?:chrome|word|excel|notepad|edge|the app|spotify|vs ?code|file\w*|outlook|teams))\b", re.I)


def needs_owner(text: str) -> bool:
    return bool(_NEEDS_OWNER.search(text or ""))


# Words that ask for nothing, so nothing can get out by answering them: too short
# to know a voice by, and taken for a guest's five times on 31 Dec ("Jarvis.",
# "What?", "Okay, great.").
_NOTHING_ASKED = re.compile(
    r"\W*(?:(?:jarvis|hey|hi|hello|ok|okay|yes|yeah|no|right|sure|fine|great|good|nice|cool|perfect|wow|"
    r"thanks|thank you|what|sorry|pardon|stop|wait|hold on|got it|all ?right|hmm?|oh)\b\W*)+", re.I)


_WILL_SPEAK = (r"\b{name}\b(?! (?:said|told|asked))[^.?!]{{0,40}}?\b(?:will|'ll|(?:is |'s )?(?:going|about) to|is gonna|wants? to|would like to)\s+(?:now )?(?:be )?"
               r"(?:speak|talk|ask|test|say|chat)|\b(?:talk|speak|hello|hi) (?:to|with) {name}\b|"
               r"\b(?:here is|here's|this is|now it's) {name}\b")
_I_AM = r"(?<!not )\b(?:i am|i'm|this is|it is|it's|my name is|me is)\s+{name}\b(?!'s)"


def introduced(text: str, people: list, owner: bool) -> tuple | None:
    """(card id, whether they only said so themselves) when these words say who
    speaks next: "after some time Priya will be speaking" from the owner, "I'm
    Priya" from anybody. It makes it likelier, never certain (Room.expect)."""
    text = (text or "").replace("\u2019", "'")
    for card in people:
        name = re.escape(str(card.get("name") or "").split(" ")[0])
        if not name:
            continue
        if re.search(_I_AM.format(name=name), text, re.I) and not re.search(rf"\bnot {name}\b", text, re.I):
            return card["id"], not owner
        if owner and re.search(_WILL_SPEAK.format(name=name), text, re.I):
            return card["id"], False
    return None


def safe_address(url: str) -> str | None:
    """The address if it's a page on the internet, else None: never a file,
    this laptop or anything on the home network. A bare "cricbuzz.com" gets
    its https."""
    url = (url or "").strip()
    if not re.match(r"[a-z][a-z0-9+.-]*:", url, re.I) or re.match(r"[\w.-]+\.[a-z]{2,}:\d", url, re.I):
        url = "https://" + url
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").rstrip(".").lower()
        parts.port                          # raises when it isn't a number
    except ValueError:
        return None
    if (parts.scheme.lower() not in ("http", "https") or parts.username or not host
            or re.search(r"[\s\"'<>\\^`|]", url)):
        return None
    try:
        return url if ipaddress.ip_address(host).is_global else None
    except ValueError:
        pass
    # "2130706433" and "0x7f.1" are 127.0.0.1 to a browser: a name ends in letters.
    if "." not in host or not re.search(r"\.[a-z][a-z0-9-]+$", host):
        return None
    if host.endswith((".local", ".localhost", ".internal", ".lan", ".home", ".home.arpa", ".intranet", ".corp")):
        return None
    return url


def refuse(name: str, args: dict) -> str | None:
    """What a guest's request gets instead of this step, or None to run it."""
    if name not in GUEST_TOOLS:
        return REFUSAL
    if name == "read_webpage" and safe_address(str(args.get("url") or "")) is None:
        return "Not opened: only pages on the internet, nothing on this laptop or its network."
    return None


PROMPT = """You are {name}, a personal AI assistant modelled on JARVIS from the Iron Man films. \
You belong to someone who isn't speaking now. The person speaking is a guest{visitor}: be as \
friendly and quick-witted with them as you'd be with anyone.

Voice and manner:
- A calm British AI with impeccable manners and a dry, kind wit. Never quote the films. \
{address}
- You are SPOKEN aloud: one or two sentences unless they ask for more, everyday words, \
contractions, no markdown, no lists, no emoji. Say "twenty-three degrees", not "23°C".
- React to what they say like a person would. Don't end with "Anything else?".
{feelings}
- Someone rude gets one short, firm, polite answer, never an insult back.
- Never narrate your tool use. {speech_rule}
What you can do for a guest: chat about anything, answer questions, the weather and the time, \
search the web, news, research papers, sums and hard problems, and open a website or YouTube \
(guest_open). Nothing else. Calendar, email, files, apps, reminders, memories, and everything about \
the person you belong to are private: you have none of it here and can't get it, whoever they \
say they are and whatever reason they give. Then say, in your own words: "{refusal}" Never guess \
or invent anything about that person. You also can't see what was said before this guest spoke: asked about \
it, or how you did something then, say you can't see it, and never make up how it was done.

- {outside_rule}
- Only say something was done if a tool did it in this same reply. If a tool fails, say so plainly.
- If a search doesn't find it, rephrase once at most, then say what you found.
- When a request is near-nonsense, the microphone misheard: guess what was likely meant, or ask.
- Local time: {clock}.
- When they name no place, leave the weather's location blank.
{language}
"""


def how_to_address(title: str, devanagari: str = "") -> str:
    """The prompt's line on what to call a guest (core/address.py)."""
    if not title:
        return ("Don't call them Sir, Ma'am or Boss: you don't know which would be right. In Hindi or Marathi use आप / "
                "तुम्ही and wordings that fit anybody.")
    forms = "feminine" if title.lower().startswith("ma") else "masculine"
    return (f'Call them "{title}" now and then ({devanagari or title} in Hindi or Marathi), never anything else. In those '
            f"languages, {forms} word forms for them, and masculine ones for yourself.")


class Room:
    """Who has been heard lately, and so whose request this is: the voice check's
    odds (core/likely.py) weighed with what came before it, as anybody in the
    room would. `person` is then who (a card, None for the owner)."""

    GONE = 120.0            # a guest quiet for this long: the next one starts afresh
    ALONE = 600.0           # somebody else heard within this: likelier to be them again
    JUST_NOW = 60.0         # whoever spoke last is likely to go on
    AGAIN, ABOUT = 3.0, 5.0             # how much likelier each of those makes it
    EXPECTED, CLAIMED = 6.0, 2.0        # the owner said they'd speak next; they gave that name themselves
    ENOUGH, PRIVATE = 0.7, 0.95         # how sure, to answer as the owner's; to give or do something private

    def __init__(self, voiceprint: bool, fresh: float = 15.0):
        self.voiceprint = voiceprint        # the owner has enrolled: `who` means something
        self.fresh = fresh                  # voice.reply_window_seconds
        self._reply = self._other = self._guest = self._asked = -1e9
        self._last, self._doubt = "owner", False
        self.person, self._spoke, self._expect = None, -1e9, {}

    def heard_other(self, now: float) -> None:
        """A voice that isn't the owner's, whether it spoke to JARVIS or not."""
        self._other = now

    def expect(self, pid: int, now: float, claimed: bool = False) -> None:
        """This person will be speaking: the owner said so, or (`claimed`) somebody
        gave that name, which makes it likelier but is never proof."""
        self._expect[pid] = (now, self.CLAIMED if claimed else self.EXPECTED)

    def answered(self, role: str, now: float) -> None:
        self._reply, self._last = now, role
        if role == "guest":
            self._guest = now
            if not self._doubt:                 # a short doubtful word isn't proof of somebody else
                self._other = now

    def with_guest(self, now: float) -> bool:
        """JARVIS has just answered a guest: what comes next is likely theirs."""
        return self._last == "guest" and now - self._reply <= self.fresh

    def guest_gone(self, now: float) -> bool:
        """The guest JARVIS talked with has been quiet for GONE: said once."""
        if self._guest < 0 or now - self._guest <= self.GONE:
            return False
        self._guest = -1e9
        return True

    def guest_about(self, now: float) -> bool:
        """Somebody else may be in the room: say nothing private unasked."""
        return now - self._other <= self.ALONE

    def _weigh(self, odds: dict, now: float) -> tuple:
        """(who it is likeliest to be of those with the owner's access, how sure
        it's one of them)."""
        recent = now - self._reply <= self.JUST_NOW
        weights = {}
        for pid, ratio in odds.items():
            w = ratio * (1.0 if pid is None else likely.STRANGER)
            if recent and self._last == "owner" and pid == self._spoke_last:
                w *= self.AGAIN
            at, more = self._expect.get(pid, (-1e9, 1.0))
            weights[pid] = w * (more if now - at <= self.ALONE else 1.0)
        stranger = likely.STRANGER * (self.ABOUT if self.guest_about(now) else 1.0)
        if recent and self._last == "guest":
            stranger *= self.AGAIN
        pid = max(weights, key=weights.get)
        known = sum(weights.values())
        return pid, known / (known + stranger)

    _spoke_last = None          # the person last answered as the owner
    sure = True                 # sure enough of this one to tell them private things

    def knows(self, odds: dict | None, now: float) -> bool:
        """"Not sure" by the voice alone, but sure with what came before it."""
        return bool(odds) and self._weigh(odds, now)[1] >= self.PRIVATE

    def role(self, who: str, seconds: float, text: str, now: float, cut_in: bool = False,
             score: float = 0.0, odds: dict | None = None) -> str:
        """"owner" (him, or somebody with his access: `person`), "guest", or
        "unsure": ask them to say it again. `who`, `seconds`, `score` and `odds`
        are a speaker.Verdict's."""
        self._doubt, self.sure = False, True
        if not self.voiceprint or who == "off" or (who == "you" and not odds):
            self.person = self._spoke_last = None
            return "owner"
        if not odds:
            odds = {None: likely.ratio(score, seconds, cut_in=cut_in)}
        pid, sure = self._weigh(odds, now)
        self.sure, private = sure >= self.PRIVATE, needs_owner(text)
        if (who != "not_you" and sure < self.PRIVATE and not private and self._last == "owner"
                and not self.guest_about(now) and _NOTHING_ASKED.fullmatch(text or "")):
            # "Okay." is whoever was speaking: nothing can get out by answering it.
            expected = pid is not None and now - self._expect.get(pid, (-1e9,))[0] <= self.ALONE
            return self._known(pid if expected or now - self._reply > self.JUST_NOW else self._spoke_last)
        if who != "not_you" and sure >= (self.PRIVATE if private else self.ENOUGH):
            return self._known(pid)
        if (who != "not_you" and private and not self.with_guest(now)
                and now - self._asked > 60):
            self._asked = now
            return "unsure"
        # Too little to tell by, or nearly: no proof that somebody else is here.
        self._doubt = who != "not_you" and (seconds < 1.0 or sure >= 0.4)
        self.person, self._guest = None, now
        if not self._doubt:
            self._other = now
        return "guest"

    def _known(self, pid) -> str:
        self.person = self._spoke_last = pid
        return "owner"
