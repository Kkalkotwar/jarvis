"""The short natural sound JARVIS makes while it thinks or looks something up:
"Let me look.", "Let me think.", "Yeah, I hear you, Sir."

A person fills that silence with something that fits what was just said; one
"One moment, Sir." for everything sounds like a machine. Chosen here in code
(no model call, no wait) and played from clips rendered ahead of time.
jarvis.py says at most one a turn, and one more ("still") when the answer is
still missing seconds later.
"""

from __future__ import annotations

import re

KINDS = ("look", "do", "think", "feel", "glad", "ok", "still", "heavy", "sorry", "unfair", "really")
AT_ONCE = ("feel", "glad", "sorry", "unfair", "really")      # said as soon as the user has been heard
_ONLY_WHEN_MEANT = ("feel", "glad", "still", "heavy", "sorry", "unfair", "really")

# {addr} is user.address_as ("Sir"), {alt} the form used now and then
# (user.address_sometimes, "Boss"); most say neither, as a person would.
# None may claim anything is done, and none is a hum ("Hmm", "Mm"): no voice says
# those well (speech_stream.spoken takes them out of the model's replies too).
LINES = {
    "english": {
        "look": ("Let me look.", "Let me check, {addr}.", "One second, I'll see.", "Having a look now."),
        "do": ("Right, on it.", "Sure, {addr}.", "Okay, give me a moment.", "Leave it with me, {alt}."),
        "think": ("Let me think.", "Let me see.", "Give me a second.", "Let me think about that, {addr}."),
        "feel": ("Yeah, I hear you, {addr}.", "Ah, I understand.", "Yeah, I get that."),
        "glad": ("Oh, nice!", "Ah, that's great, {addr}."),
        "ok": ("Right.", "Okay.", "I see, {addr}."),
        "still": ("Still on it, {addr}.", "Still with you, {addr}.", "Bear with me, {addr}.",
                  "Still thinking, {addr}."),
        # The user, 29 Dec: "let me know earlier you are loading the model".
        "heavy": ("This one needs my stronger model, {addr}. Give me up to half a minute.",
                  "I'm handing this to my heavier model, {addr}. It'll take a little while."),
        "sorry": ("Oh, no.", "Oh, {addr}. I'm so sorry."),
        "unfair": ("Oh, that's not right.", "What? That's not fair, {addr}."),
        "really": ("Wait, really?", "Oh? Go on, {addr}."),
    },
    "hindi": {
        "look": ("जी, {addr}, देखता हूँ।", "एक पल, {addr}।"),
        "do": ("अभी करता हूँ, {alt}।", "जी, {addr}, अभी।"),
        "think": ("सोचने दीजिए, {addr}।", "बस एक सेकंड, {addr}।"),
        "feel": ("समझता हूँ, {addr}।",),
        "glad": ("अरे वाह, {addr}!",),
        "ok": ("अच्छा, {addr}।",),
        "still": ("अभी सोच रहा हूँ, {addr}।",),
        "heavy": ("इसके लिए बड़ा मॉडल लगेगा, {addr}। आधा मिनट दीजिए।",),
        "sorry": ("अरे नहीं, {addr}।",),
        "unfair": ("यह तो ठीक नहीं हुआ, {addr}।",),
        "really": ("सच में, {addr}?",),
    },
    "marathi": {
        "look": ("हो, {addr}, बघतो.", "एक क्षण, {addr}."),
        "do": ("लगेच करतो, {alt}.", "हो, {addr}, लगेच."),
        "think": ("विचार करू द्या, {addr}.", "एक सेकंद, {addr}."),
        "feel": ("समजतंय मला, {addr}.",),
        "glad": ("अरे वा, {addr}!",),
        "ok": ("बरं, {addr}.",),
        "still": ("अजून विचार करतोय, {addr}.",),
        "heavy": ("यासाठी मोठं मॉडेल लागेल, {addr}. अर्धा मिनिट द्या.",),
        "sorry": ("अरे नाही, {addr}.",),
        "unfair": ("हे बरोबर नाही झालं, {addr}.",),
        "really": ("खरंच, {addr}?",),
    },
}

# Only about the user themselves: "a tired suspension" isn't a feeling.
_ME = r"\b(?:i'?m|i am|i feel|i'?ve been|i was|i'?m feeling|feeling)\b[^.!?]{0,30}\b"
_FEEL = re.compile(
    _ME + r"(?:tired|exhausted|stressed|sad|upset|worried|anxious|frustrated|sick|unwell|lonely|"
    r"overwhelmed|angry|nervous|scared|down|depressed|fed up|burnt out|burned out)\b"
    r"|\b(?:long|bad|rough|hard|tough|terrible|awful) (?:day|week|night)\b"
    r"|\bmy \w+ (?:died|passed away)\b|\bi (?:failed|lost)\b"
    r"|\b(?:i|my)\b[^.!?]{0,40}\b(?:rejected|turned down)\b"
    r"|\bi (?:didn'?t|did not) (?:get|win|pass)\b", re.I)
_GLAD = re.compile(
    r"\bi (?:finally |just |actually )?(?:got|won|passed|finished|cleared|cracked)\b[^.!?]{0,40}"
    r"\b(?:promotion|promoted|job|offer|exam|test|award|prize|project|interview|it)\b"
    r"|\bmy \w+(?: \w+)? (?:got|was|is|has been) (?:approved|accepted|selected|published)\b"
    r"|" + _ME + r"(?:happy|excited|thrilled|delighted)\b"
    r"|\b(?:good|great) news\b", re.I)
_QUESTION = re.compile(r"\?\s*$|^\W*(?:what|why|how|who|when|where|which|is|are|do|does|did|can|"
                       r"could|would|should|will|explain|tell me|solve|compare)\b", re.I)
# "Ok, ok tell me how the solar system works." is a question all the same.
_OPENERS = re.compile(r"^\W*(?:(?:ok|okay|so|well|now|and|hey|hi|please|jarvis|alright|right)\b\W*)+", re.I)
_THINKING_TOOLS = frozenset({"solve_carefully", "calculate", "quick_model"})


def kind_for(request: str, tool: str | None = None) -> str:
    """What sort of reaction fits: by the tool about to run, else the words."""
    if tool:
        from core.brain import READ_ONLY_TOOLS

        if tool in _THINKING_TOOLS:
            return "think"
        return "look" if tool in READ_ONLY_TOOLS or tool == "show_my_day" else "do"
    from core.mood import notice

    text = (request or "").strip()
    given = notice(text)
    for feeling, kind in (("grief", "sorry"), ("anger", "unfair"), ("surprise", "really")):
        if feeling in given:
            return kind
    if not text.endswith("?"):
        if _FEEL.search(text):
            return "feel"
        if _GLAD.search(text):
            return "glad"
    return "think" if _QUESTION.search(_OPENERS.sub("", text)) else "ok"


def pick(ready: list, kind: str, kinds: dict[str, str]):
    """The next (text, clip) of this kind from `ready`, which is reordered so
    lines take turns. While none of that kind is rendered yet, a neutral one;
    never "On it" to someone who's upset, nor sympathy for a weather question,
    nor "still thinking" before anything else was said."""
    fits = [a for a in ready if kinds.get(a[0], kind) == kind]
    if not fits and (kind == "heavy" or kind not in _ONLY_WHEN_MEANT):
        fits = [a for a in ready if kinds.get(a[0]) not in _ONLY_WHEN_MEANT]
    if not fits:
        return None
    ready.remove(fits[0])
    ready.append(fits[0])
    return fits[0]


_HELP_DESK = re.compile(
    r"\W*(?:(?:just|please|so|and|feel free to|do) )*let me know "
    r"(?:(?:if|whether) (?:you(?:'d| would) like|you (?:want|need|have|prefer)|any of (?:these|those|them|that))|"
    r"(?:what|which)(?: one| ones)? (?:you(?:'d| would) (?:like|prefer)|you (?:want|need|think|prefer)))\b[^.?!,]{0,70}[.!]*\W*|"
    r"\W*(?:so |and |now )?how (?:can|may|could|might) i (?:help|assist|be of (?:service|help|assistance))(?: you)?"
    r"(?: (?:today|tonight|now|right now|further|this (?:morning|afternoon|evening)|with (?:that|anything)(?: else)?))*,?(?: \w+)?\?\W*|"
    r"\W*if there(?:'s| is) anything else you(?:'d like| need| want)\b[^?]{0,50}", re.I)
_CLOSER = re.compile(
    r"\W*(?:just |please )?let me know if (?:you (?:need|want|would like|have)|you'd like|there(?:'s| is))\s+"
    r"(?:anything|something) else\b.{0,40}|\W*(?:is there |do you need )?anything else\b[^?]{0,40}\?\W*", re.I)


def is_closer(sentence: str) -> bool:
    """"Let me know if you need anything else.": a help desk's line, not a
    friend's. PERSONA rules it out and the model says it all the same."""
    line = (sentence or "").strip().replace("’", "'")
    return bool(_CLOSER.fullmatch(line) or _HELP_DESK.fullmatch(line) and not re.search(r"\bme to\b", line))


def without_opener(sentence: str, names: tuple[str, ...] = ()) -> str:
    """The answer's first sentence without its own "Right, ..." or "Hmm, ...":
    a reaction was just said, and two in a row sound odd."""
    who = "|".join(re.escape(n) for n in names if n)
    m = re.match(r"\s*(?:ah|oh|right|well|so|okay|ok|hm+|mm+|sure(?: thing)?|alright|yeah|got it|of course|"
                 r"certainly|absolutely|gladly|no problem|will do|understood|very well)"
                 + (rf"(?:,?\s+(?:{who})\b)?" if who else "")
                 + r"(?:\s*[,.!…]+(?:\s+|$)|\s*[–—]\s*|\s+-\s+)", sentence, re.I)
    if not m:
        return sentence
    rest = sentence[m.end():]
    return rest[:1].upper() + rest[1:]
