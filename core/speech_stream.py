"""Cuts a reply that's still arriving into pieces the voice can speak.

Gemini streams text in uneven chunks ("When you", " press the brake pedal,
master cylinder "...). The voice needs whole sentences: a piece cut
mid-word sounds broken, and one piece per reply means waiting for all of it.
"""

from __future__ import annotations

import re

# Words whose trailing dot isn't a sentence end ("Dr. Rao", "e.g. this").
_ABBREVIATIONS = {"mr", "mrs", "ms", "dr", "prof", "st", "vs", "etc", "e.g",
                  "i.e", "approx", "fig", "jr", "sr", "inc", "ltd"}
# A sentence end: . ! ? … or the Devanagari danda । ॥ (Hindi and Marathi
# replies), optionally closing quotes/brackets, then space.
_END = re.compile(r"[.!?…।॥]+[\"')\]*_`]*(?=\s)")
_SOFT = re.compile(r"[,;:]\s|\s[-–—]\s")

_LINK = re.compile(r"!?\[([^\]]+)\]\([^)\s]*\)")
_LINE_MARK = re.compile(r"^\s*(?:#{1,6}\s+|[-*•+]\s+|>\s+|(?:[-*_]\s*){3,}$)", re.M)
# * and _ at the edge of a word, not between two ("2*3", my_file) or alone ("2 * 3").
# "Hmm", "Hm", "Mm", "Um" opening a sentence: no voice makes these sounds well
# (Ryan says "hum"; the user, 28 Dec). Punctuation must follow: "HM Treasury".
_HUM = re.compile(r"(^|[.!?…]\s+)(?:h+m+|m{2,}|mhm+|u+m+|u+h+)(?:[,.!?…]+|\s[-–—])(?:\s+(\w)|\s*$)", re.I)
_EMPHASIS = re.compile(r"(?<!\w)[*_]+(?=[^\s*_])|(?<=[^\s*_])[*_]+(?!\w)")


def spoken(text: str) -> str:
    """The text as the voice should get it: without markdown, which it reads
    out or stumbles on (the model is told not to write any, and now and then
    does), and without "Hmm" and the like."""
    text = _LINE_MARK.sub("", _LINK.sub(r"\1", text or ""))
    text = _HUM.sub(lambda m: m[1] + (m[2] or "").upper(), text)
    return _EMPHASIS.sub("", text.replace("**", "*")).replace("`", "").strip()


class SentenceSplitter:
    """feed() text as it streams in and get back each complete sentence;
    flush() at the end for whatever is left.

    - Cuts at . ! ? … followed by whitespace, and at line breaks. Not at
      "Dr." or "e.g.", and not inside "3.5" or "example.com" (no space after).
    - The FIRST piece may be cut early, at a comma or similar, once it's
      `first_min_chars` long, so a long opening sentence starts playing
      sooner. Kept high (80) on purpose: Gemini's text arrives within a
      fraction of a second, so cutting short sentences early only breaks
      their phrasing ("...in the evening," | "Boss."). The comma itself
      may come from FIRST_CUT_MIN_CHARS on: a 150-character opening whose
      only comma was at 30 had to be synthesised whole, and JARVIS's
      first word came 3 s after the text did.
    - A run with no boundary at all is cut at `max_chars`, at a space."""

    FIRST_CUT_MIN_CHARS = 25

    def __init__(self, first_min_chars: int = 80, max_chars: int = 240,
                 keep_with: tuple[str, ...] = ()):
        self.first_min_chars = first_min_chars
        self.max_chars = max_chars
        # Words an early cut mustn't split off (the way JARVIS addresses the
        # user): "...in London," | "Boss, with a high of 13" sounded choppy,
        # so the cut moves past it: "...in London, Boss," | "with a high...".
        words = [re.escape(w) for w in keep_with if w]
        self._keep = (re.compile(r"\s*(?:" + "|".join(words) + r")\b[,.!?;:]", re.I)
                      if words else None)
        self._buf = ""
        self._first = True

    def feed(self, delta: str) -> list[str]:
        self._buf += delta or ""
        out = []
        while (piece := self._take()) is not None:
            piece = spoken(piece)
            if piece:
                out.append(piece)
                self._first = False
        return out

    def at_sentence_end(self) -> bool:
        """What's waiting is a whole sentence (nothing has followed it yet)."""
        return bool(re.search(r"[.!?…।॥][\"')\]*_`]*\s*$", self._buf))

    def flush(self, more: bool = False) -> list[str]:
        """What's left; `more`: the reply goes on after it."""
        piece, self._buf = spoken(self._buf), ""
        self._first = not more
        return [piece] if piece else []

    # ------------------------------------------------------------------
    def _cut(self, at: int, skip: int = 0) -> str:
        piece, self._buf = self._buf[:at], self._buf[at + skip:]
        return piece.strip().lstrip("-–—").strip()

    def _early(self, end: int) -> str | None:
        """The first piece, cut at its first comma (or similar) when the
        text up to `end` is long, however it arrived: whole, or in chunks."""
        if not self._first or end < self.first_min_chars:
            return None
        least = min(self.FIRST_CUT_MIN_CHARS, self.first_min_chars // 2)
        for m in _SOFT.finditer(self._buf, 0, end):
            if m.start() < least:
                continue
            if self._keep is not None and self._keep.match(self._buf, m.end()):
                continue                    # "..., Boss," stays together
            return self._cut(m.start() + 1)
        return None

    def _take(self) -> str | None:
        buf = self._buf
        newline = buf.find("\n")
        for m in _END.finditer(buf):
            if 0 <= newline < m.start():
                break                       # a line break comes first
            word = re.search(r"(\S+)$", buf[:m.end()])
            token = word.group(1).lower().rstrip("\"')]") if word else ""
            if token.endswith(".") and token[:-1] in _ABBREVIATIONS:
                continue
            if re.fullmatch(r"[a-z]\.", token):      # an initial: "J. Smith"
                continue
            return self._early(m.end()) or self._cut(m.end())
        if newline >= 0:
            return self._early(newline) or self._cut(newline, skip=1)
        early = self._early(len(buf))
        if early:
            return early
        if len(buf) >= self.max_chars:
            space = buf.rfind(" ", 0, self.max_chars)
            return self._cut(space if space > 0 else self.max_chars)
        return None
