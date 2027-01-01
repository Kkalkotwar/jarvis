"""What JARVIS knows about you, and remembers between sessions."""

from __future__ import annotations

import re
from datetime import datetime

from skills.registry import boolean, integer, obj, s


def register(reg) -> None:
    mem = reg.memory

    def nobody_said(fact: str) -> bool:
        """The model kept "enjoys hiking in the Alps" from nowhere (1 Jan). A
        fact has to come from the user's words now, or from this conversation;
        asked to remember something, whatever it writes is a try at that."""
        from core.memory import _words, stem

        now = reg.user_text or ""
        if not now.strip() or re.search(r"(?<!you )\bremember\b(?! me\b)|\bnote\b|\bkeep (?:it|that|this) in mind\b|\bsave\b", now, re.I) or re.search(r"[^\W\d_a-zA-Z\u00c0-\u024f]", now):
            return False                    # nothing to compare, or said in Hindi and noted in English
        words = {w for w in _words(fact) if stem(w) not in {stem(x) for x in _words(reg.cfg.user_name)} | {"user"}}
        said = {stem(w) for w in re.findall(r"[\w']+", now.lower())}
        return bool(words) and not any(stem(w) in said for w in words) and (
            2 * sum(bool(reg.seen(w)) for w in words) < len(words))

    def remember(topic: str, fact: str, kind: str = "user") -> str:
        if (known := mem.known(fact, me=reg.cfg.user_name)) is not None:
            return f"Already noted: {known}"
        if nobody_said(fact):
            return "Not saved: the user didn't say that, now or earlier in this conversation. Only keep what they told you."
        return mem.remember(topic, fact, kind)

    def recall(query: str = "", limit: int = 25, learned: bool = False) -> str:
        rows = mem.learned(limit) if learned else mem.recall(query, limit)
        if learned and not rows:
            return "Nothing learned from conversations yet."
        if not rows:
            return "Nothing on file about that."
        return "\n".join(f"[{r['topic']}, {datetime.fromtimestamp(r['updated']):%d %b %Y}] "
                         f"{r['fact']}" for r in rows)

    def forget(query: str) -> str:
        return mem.forget(query)

    def search_past_conversations(query: str, limit: int = 10) -> str:
        rows = mem.search_history(query, limit)
        if not rows:
            return "Nothing in our history about that."
        return "\n".join(f"{r['when']} — {r['role']}: {r['content'][:300]}"
                         for r in rows)

    def standing_answers(ask_again_about: str = "") -> str:
        if ask_again_about.strip():
            gone = mem.drop_rules(ask_again_about)
            return (f"Removed. You'll be asked again before: {'; '.join(dict.fromkeys(gone))}." if gone
                    else "Nothing like that was set, so nothing changed.")
        rules = {a: list(dict.fromkeys(r["words"] for r in mem.rules() if r["answer"] == a))
                 for a in ("yes", "no")}
        said = [f"{how}: {'; '.join(rules[a])}." for a, how in
                (("yes", "Done without asking"), ("no", "Never done")) if rules[a]]
        return " ".join(said) or ("None: you ask every time. The user sets one by answering "
                                  "'always yes' or 'always no' when you ask.")

    reg.add("standing_answers", "What the user has answered 'always yes' or 'always no' to: list it "
            "('what have I always allowed?'), or start asking again ('start asking me again about "
            "emails'). It can't set one: that's only said when you ask before a step.",
            obj({"ask_again_about": s("What to ask about again: 'emails to Rahul', 'emails', "
                                      "'everything'. Blank just lists them.")}), standing_answers)

    reg.add("remember", "Save something durable about the user, "
            "their preferences or their projects (about somebody else: remember_person). Use this whenever they tell you "
            "something worth keeping. Don't announce that you used it. Not for "
            "which language to speak: a request to speak Hindi or Marathi is for "
            "this conversation and is tracked already.",
            obj({"topic": s("Short category, e.g. 'preferences', 'family', "
                            "'work', 'health routine'."),
                 "fact": s("The fact, written as a full short sentence."),
                 "kind": s("user (about them, the default), project, research, decision, or joke (a running "
                           "joke the two of you have, when one is born).",
                           enum=["user", "project", "research", "decision", "joke"])},
                ["topic", "fact"]), remember)

    reg.add("recall", "Look up what you've saved: facts about the user, projects, decisions, "
            "research, and the documents and builds you finished.",
            obj({"query": s("Keyword to filter by. Blank returns everything."),
                 "limit": integer("Max items."),
                 "learned": boolean("Only what you picked up by yourself ('what have you "
                                    "learned about me?').")}), recall)

    reg.add("forget", "Delete saved facts matching a phrase. For 'forget that', words from the "
            "fact just mentioned.",
            obj({"query": s("The words that matter, from the fact itself: 'chai over coffee'.")}, ["query"]), forget)

    reg.add("search_past_conversations",
            "Search everything you and the user have ever said to each other.",
            obj({"query": s("What to look for."),
                 "limit": integer("Max results.")}, ["query"]),
            search_past_conversations)
