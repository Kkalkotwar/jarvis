"""What JARVIS knows about you, and remembers between sessions."""

from __future__ import annotations

from skills.registry import integer, obj, s


def register(reg) -> None:
    mem = reg.memory

    def remember(topic: str, fact: str) -> str:
        return mem.remember(topic, fact)

    def recall(query: str = "", limit: int = 25) -> str:
        rows = mem.recall(query, limit)
        if not rows:
            return "Nothing on file about that."
        return "\n".join(f"[{r['topic']}] {r['fact']}" for r in rows)

    def forget(query: str) -> str:
        return mem.forget(query)

    def search_past_conversations(query: str, limit: int = 10) -> str:
        rows = mem.search_history(query, limit)
        if not rows:
            return "Nothing in our history about that."
        return "\n".join(f"{r['when']} — {r['role']}: {r['content'][:300]}"
                         for r in rows)

    reg.add("remember", "Save something durable about the user, their people, "
            "their preferences or their projects. Use this whenever they tell you "
            "something worth keeping. Don't announce that you used it. Not for "
            "which language to speak: a request to speak Hindi or Marathi is for "
            "this conversation and is tracked already.",
            obj({"topic": s("Short category, e.g. 'preferences', 'family', "
                            "'work', 'health routine'."),
                 "fact": s("The fact, written as a full short sentence.")},
                ["topic", "fact"]), remember)

    reg.add("recall", "Look up what you've saved about the user.",
            obj({"query": s("Keyword to filter by. Blank returns everything."),
                 "limit": integer("Max items.")}), recall)

    reg.add("forget", "Delete saved facts matching a phrase.",
            obj({"query": s("What to forget.")}, ["query"]), forget)

    reg.add("search_past_conversations",
            "Search everything you and the user have ever said to each other.",
            obj({"query": s("What to look for."),
                 "limit": integer("Max results.")}, ["query"]),
            search_past_conversations)
