"""Hard problems go to a stronger model that thinks before it answers.

The everyday model (assistant.model) runs with minimal thinking, for speed.
It's right on everyday maths, but it counted the ways to tile a 2x10 board
with dominoes and L-trominoes as 4,860 (the answer is 1,255), where
gemini-3-flash-preview with "low" thinking was right. Measured 2 Dec 2026,
streamed, seconds to its first words (every answer right):

                 easy (probability)   medium (brake heat)   hard (tiling)
    low                4.5                  4.4                 13.6
    medium             4.2                  5.3                 33.7
    high               5.6                 11.7                 55.2

Hence "low" (assistant.reasoning_thinking). The pro models answer 429 on
the free tier (they need billing); add one to assistant.reasoning_models
once it's enabled.

Latency: the answer is streamed straight into the voice through
Registry.speak() as it's written, and returned as a SpokenAnswer, so the
brain ends the turn there instead of passing it back through the everyday
model (one round trip, ~1-2 s, saved, and nothing said twice).
"""

from __future__ import annotations

import re

from google.genai import types

from core import gemini
from skills.registry import SpokenAnswer, boolean, obj, s

SPEECH = ("You solve hard problems for {name}, a voice assistant talking to {user}. "
          "Work it out carefully, then answer for SPEECH: the result first, in one "
          "sentence, then the key steps in two to five short sentences. Plain words "
          "only: no markdown, no LaTeX, no lists, no symbols a voice can't read; say "
          "'x squared', 'pi over four', 'the square root of two'. Give units and "
          "sensible rounding. Never mention code, tools or checking your work. If "
          "the problem rests on fiction or speculation (a film's device, an imagined "
          "machine), say in one short sentence which parts are established science "
          "and which are invented, and never present made-up quantities as real results.")
WRITTEN = ("You solve hard problems for {name}, an AI assistant. Work it out carefully, "
           "then give the full worked solution: the result first, then every step, with "
           "equations in LaTeX between $...$ (inline) or $$...$$ (on their own line), "
           "and units throughout. It will be written into a document or used for a "
           "further step, not read aloud. If the problem rests on fiction or "
           "speculation, say plainly which parts are established science and which "
           "are invented, and never present made-up quantities as real results.")

# Stray markdown or LaTeX would be read out symbol by symbol. Removed per
# character, so it works on streamed pieces that split a "**" in two.
_UNSPEAKABLE = str.maketrans("", "", "*`#$\\")

# Said before an answer from the cache's store (Phase 9, layer 4): the same
# problem, worked out before, answered in under a second instead of 4-14 s.
EARLIER = "I worked this one out earlier. "
_DROPPED = " (The connection dropped before the end.)"


# "Can you help me with complex algebra questions?" reached here as "Complex
# algebra assistance requested": 53 and 90 s for a problem nobody had given
# (29 Dec). With none of these words, something is left if there is one.
_NO_PROBLEM = re.compile(
    r"\b(?:an?|the|some|any|his|her|their|my|your|of|with|in|on|for|to|by|and|or|about|from|"
    r"complex|complicated|difficult|hard|tough|tricky|advanced|general|various|several|specific|certain|"
    r"help\w*|assist\w*|support|solv\w*|work\w*|answer\w*|explain\w*|request\w*|ask\w*|want\w*|"
    r"need\w*|like|would|could|can|please|user|he|she|they|i|me|you|is|are|be|not|no|yet|provided|given|"
    r"questions?|problems?|issues?|equations?|exercises?|tasks?|topics?|sums?|things?|"
    r"algebra\w*|maths?|mathematic\w*|calculus|geometry|trigonometry|statistics|probability|"
    r"physics|chemistry|biology|engineering|science|logic|puzzles?)\b", re.I)
NOTHING_YET = ("NOTHING TO SOLVE YET: the user hasn't given a problem, only asked for help. Say in one "
               "short sentence that you can, and ask for the problem.")


def nothing_to_solve(problem: str) -> bool:
    return not re.search(r"\w", _NO_PROBLEM.sub(" ", problem or ""))


def solve_carefully(reg, problem: str, speak_answer: bool = True,
                    check_with_code: bool = False, llm=None) -> str:
    if nothing_to_solve(problem):
        return NOTHING_YET
    cfg = reg.cfg
    mode = "spoken" if speak_answer else "written"
    cache = getattr(reg, "cache", None)
    # Checking with code is a request for fresh work: never from the store.
    if cache is not None and not check_with_code:
        try:
            known = cache.answer_for(problem, mode)
        except Exception:
            known = None
        if known:
            if not speak_answer:
                return known
            text = EARLIER + known
            return SpokenAnswer(text, bool(reg.speak(text)))
    tell = getattr(reg, "heads_up", None)
    if tell is not None:
        tell()                  # "This one needs my stronger model, Sir."
    llm = llm or gemini.shared(cfg)
    chain = cfg.strong_models
    level = str(cfg.get("assistant.reasoning_thinking", "low")).upper()
    timeout = float(cfg.get("assistant.reasoning_timeout_seconds", 90))
    config = types.GenerateContentConfig(
        system_instruction=(SPEECH if speak_answer else WRITTEN).format(
            name=cfg.assistant_name, user=cfg.user_name),
        thinking_config=types.ThinkingConfig(
            thinking_level=(getattr(types.ThinkingLevel, level, None)
                            or getattr(types.ThinkingLevel, "LOW", None))),
        tools=([types.Tool(code_execution=types.ToolCodeExecution())]
               if check_with_code and cfg.service != "openrouter" else None),
        # Without it the SDK prints an "automatic function calling" warning
        # into the console on every call.
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        max_output_tokens=int(cfg.get("assistant.reasoning_max_tokens", 8192)),
        # Thinking on a hard problem can outlast the everyday 20 s deadline.
        http_options=gemini.long_request(timeout),
    )
    pieces: list[str] = []
    spoken = False
    complete = True         # kept for next time only if it came back whole
    model = ""
    try:
        for chunk, model in llm.stream(
                contents=[problem], config=config, models=chain,
                hedge=float(cfg.get("assistant.reasoning_hedge_seconds", 12)),
                first_within=float(cfg.get("assistant.reasoning_first_words_seconds", 45))):
            cand = chunk.candidates[0] if chunk.candidates else None
            content = getattr(cand, "content", None)
            for p in (getattr(content, "parts", None) or []) if content else []:
                if not p.text or getattr(p, "thought", False):
                    continue        # thoughts, code it ran, the code's output
                text = p.text.translate(_UNSPEAKABLE) if speak_answer else p.text
                pieces.append(text)
                if speak_answer and reg.speak(text):
                    spoken = True
            if reg.cancelled():
                complete = False
                break               # the user cut in: keep what they heard
    except gemini.AllModelsBusy:
        return ("NOT SOLVED: every reasoning model is busy right now. Answer from "
                "your own knowledge if you can, and say it hasn't been checked.")
    except Exception as e:
        if not pieces:
            return f"Couldn't reach the reasoning model: {gemini.short_error(e)}"
        complete = False
        pieces.append(_DROPPED)
    answer = "".join(pieces).strip()
    if not answer:
        return "The reasoning model sent back no answer. Answer it yourself if you can."
    if cache is not None and complete:
        try:
            cache.keep_answer(problem, mode, answer, str(model or ""))
        except Exception:
            pass
    return SpokenAnswer(answer, spoken) if speak_answer else answer


def register(reg) -> None:
    check = {} if reg.cfg.service == "openrouter" else {        # Google's own sandbox
        "check_with_code": boolean("true only for heavy number crunching "
                                   "(long arithmetic, statistics on a list of "
                                   "numbers, iterations): it verifies with "
                                   "Python, about two seconds slower.")}
    reg.add("solve_carefully",
            "Hand a HARD problem to a stronger model that reasons step by step "
            "before answering: multi-step maths (algebra, calculus, combinatorics, "
            "probability, proofs), physics, chemistry, biology and engineering "
            "calculations, statistics, logic puzzles, algorithms, design trade-offs "
            "with numbers. Use it when a wrong answer would matter and the question "
            "needs more than recall or a single formula. Only with the actual "
            "problem in hand: asked whether you can help, say yes and ask for it. Not for simple arithmetic "
            "(calculate), unit conversions, definitions or facts: answer those "
            "yourself, it's faster. Takes about 5 to 15 seconds. With speak_answer "
            "its answer is spoken to the user directly and ends your reply.",
            obj({"problem": s("The complete problem: every number, unit and "
                              "condition the user gave, plus any context from "
                              "the conversation it depends on."),
                 "speak_answer": boolean("true (default): the user hears the answer "
                                         "now, spoken directly. false: you get the "
                                         "full worked solution back for a next step, "
                                         "such as writing it into a document."),
                 **check},
                ["problem"]),
            lambda problem, speak_answer=True, check_with_code=False:
                solve_carefully(reg, problem, speak_answer, check_with_code))
