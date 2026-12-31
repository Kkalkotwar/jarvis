"""Which language JARVIS replies in: decided here, in code, not by the model.

On 2 Dec 2026 the fast model answered "I told you, can we speak in Hindi?"
in Marathi (agreeing, in Marathi, to switch to Hindi). A remembered fact
said the user "wants to converse in Marathi", and the conversation had
already switched languages twice, so the model was guessing from history.
Now a request to switch is recognised here, Brain keeps the one reply
language and names it in every system prompt, and the voice reads
Devanagari in that language's voice.

The text checked is what Whisper wrote: English, or spoken Hindi translated
into English ("Talk in Hindi."), sometimes romanised ("Hindi mein baat
karo."). Translating ("say hello in Hindi"), writing something in Hindi
("reply to the email in Hindi") or complaining ("why are you speaking in
English?") isn't a request to switch.
"""

from __future__ import annotations

import re

LANGUAGES = ("english", "hindi", "marathi")

# How each name turns up in a transcript, mishearings Whisper makes included.
_NAMES = {
    "english": r"english|angrezi|angreji|अंग्रेज़ी|अंग्रेजी|इंग्लिश",
    "hindi": r"hindi|hindee|hindu|हिंदी|हिन्दी",
    "marathi": r"marathi|marati|maharathi|मराठी",
}
# (?![a-z]) rather than \b after a name: \b doesn't work after Devanagari
# vowel signs, which Python doesn't count as word characters.
_LANG = "(?P<lang>" + "|".join(_NAMES.values()) + r")(?![a-z])"
_VERB = (r"speak|talk|reply|respond|answer|converse|chat|communicate|continue|switch|"
         r"change|shift|go back|come back|move|stick|carry on|bolo|baat karo")
# Words that may come between the verb and "in Hindi" ("talk to me in Hindi",
# "change the language to Hindi"). Anything else ("reply to the email in
# Hindi") is about something other than how JARVIS speaks.
_GAP = (r"to|with|me|us|only|just|now|from|on|then|please|about|all|always|again|back|"
        r"the|language|properly|over|it|everything|anything|completely|fully")
_ASKED = [re.compile(p, re.I) for p in (
    # "speak in Hindi", "talk to me in Marathi", "switch to English",
    # "can you start speaking in Hindi"
    rf"(?:\b(?:{_VERB})|\b(?:start|keep|begin|try|prefer|like|love|go on|continue)\s+"
    rf"(?:speaking|talking|replying|answering|chatting))"
    rf"(?:\s+(?:{_GAP})){{0,4}}\s+(?:in|to|into|with)\s+{_LANG}",
    # "back to English", "Okay, back to Hindi now" (31 Dec: it answered the message before)
    rf"^\W*(?:(?:ok|okay|so|now|right|alright|please|jarvis|and|let'?s|can we|go|come|switch|change|get)\W+)*back\s+(?:to|in|into)\s+{_LANG}",
    # "speaking Hindi now", "English again"
    rf"\b(?:speaking|talking)\s+(?:in\s+)?{_LANG}\s+(?:now|please|from now)", rf"^\W*(?:(?:ok|okay|now|so)\W+)*{_LANG}\s+again\b",
    # "speak Hindi", "let's talk Marathi"
    rf"\b(?:speak|talk)\s+{_LANG}",
    # "Hindi mein baat karo", "हिंदी में बात करो"
    rf"{_LANG}\s+(?:mein|me|mai|में)\s+(?:baat|bol\w*|बात|बोल)",
)]
# "Hindi, please." / "In Marathi only." / "Yes, Hindi." (to "did you mean
# Hindi?") / "No, English." / "English from now on."
_ALONE = re.compile(r"^\s*(?:(?:yes|yeah|yep|no|nope|okay|ok|haan|han|nahi|actually|so)[\s,.!]+)*"
                    rf"(?:in\s+)?{_LANG}[\s,]*(?:please|only|now|from now on|yaar|bhai)?"
                    r"[\s,]*(?:please)?[.!?]*\s*$", re.I)
# "why are you speaking in English", "instead of speaking English",
# "don't speak Hindi", "stop talking in Marathi", "instead of English"
_REFUSED = re.compile(
    r"(?:\b(?:why are you|why do you|why you|instead of|rather than|don'?t|"
    r"do not|stop|no more|(?<!why )not)\s+(?:[\w']+\s+){0,2}?"
    r"(?:speak|talk|repl|respond|answer|us)\w*\s+(?:in\s+)?"
    rf"|\b(?:instead of|rather than)\s+(?:in\s+)?){_LANG}", re.I)


def _named(match) -> str | None:
    word = (match.group("lang") or "").lower()
    for name, pattern in _NAMES.items():
        if re.fullmatch(pattern, word, re.I):
            return name
    return None


def requested(text: str, current: str = "english") -> str | None:
    """The language this message asks JARVIS to speak from now on, or None.

    "I told you to speak in Hindi, why are you speaking in English?" is
    Hindi: a language asked for wins over one complained about. "Stop
    speaking Hindi" on its own goes back to English."""
    t = (text or "").strip()
    if not t:
        return None
    refused = {_named(m) for m in _REFUSED.finditer(t)}
    for pattern in _ASKED:
        for m in pattern.finditer(t):
            name = _named(m)
            if name and name not in refused:
                return name
    m = _ALONE.match(t)
    if m:
        return _named(m)
    if current in refused and current != "english":
        return "english"
    return None


_ONLY = re.compile(
    rf"\W*(?:(?:ok|okay|so|now|and|right|alright|yes|yeah|no|please|jarvis|just|then|let'?s|i said|i want you to|can (?:you|we)|could (?:you|we)|"
    rf"will you|you (?:can|should)|start|{_VERB}|speaking|talking|replying|answering|go|come|get|to|with|me|in|into|back|the|language|"
    rf"only|from|on|again|mein|me|baat|karo|kar|{_LANG.replace('?P<lang>', '?:')})\b\W*)+", re.I)


def only_switch(text: str) -> bool:
    """The whole message is about which language to speak: nothing for the model."""
    return bool(requested(text) or requested(text, "hindi")) and bool(_ONLY.fullmatch((text or "").strip()))


def switched(language: str, title: str) -> str:
    """What JARVIS says to it, in that language."""
    return {"hindi": f"ठीक है {title}, अब हिंदी में बात करते हैं।", "marathi": f"ठीक आहे {title}, आता मराठीत बोलूया."}.get(
        language, f"Back to English, {title}.")


def prompt_line(language: str, user: str) -> str:
    """The system prompt's last word on which language to reply in."""
    for name in ("hindi", "marathi"):
        if language == name:
            other = "Marathi" if name == "hindi" else "Hindi"
            return (f"Reply language: {name.title()}, as {user} asked. Write every sentence "
                    f"in {name.title()} in Devanagari script: not {other}, not English, not "
                    f"romanised (names and technical terms may stay as they are). Keep to "
                    f"{name.title()} until {user} asks for another language, even when "
                    f"{user} speaks English: speech is transcribed into English.")
    return (f"Reply language: English. If this message itself asks for an answer in another "
            f"language (a joke in Hindi, say), give that answer in it, in Devanagari for "
            f"Hindi or Marathi; otherwise English, whatever earlier replies used.")


_PREFERENCE = re.compile(r"\b(?:speak|talk|convers|repl|respond|communicat|chat)\w*\b"
                         r"[^.]*\b(?:hindi|marathi|english)\b"
                         r"|\b(?:hindi|marathi|english)\b[^.]*\b(?:speak|talk|convers|repl)\w*",
                         re.I)


def is_language_preference(fact: str) -> bool:
    """A remembered fact about which language to speak ("Kunal speaks
    Marathi and wants to converse in Marathi."). The reply language is set
    by the conversation, so these are left out of the system prompt: one
    such fact made the model answer a request for Hindi in Marathi."""
    return bool(_PREFERENCE.search(fact or ""))
