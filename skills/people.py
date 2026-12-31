"""The people in the user's life (Phase 11): a card each, kept on this laptop,
and a visitor's voice if they agree to it. Only what was said is kept: nobody's age
is ever guessed, and only "Sir" or "Ma'am" from a voice (core/address.py). A card goes with a request only when it names
the person (Brain._people_for), and never with a guest's.

One card can be given the owner's own access (trust_person, 30 Dec): known by
their voice, that person is answered as the owner is. Only the owner's own
voice gives it or takes it away (Jarvis._only_owner_may)."""
from __future__ import annotations

import difflib
import re
import time

from skills.registry import SpokenAnswer, boolean, obj, s


# "She's not a guest, she's an owner too." Asked on the real model (31 Dec), it said
# "Priya's access is sorted" and called nothing, two times in three: so the words are
# understood here, and the model then has to use the tool (Brain._must). The user is
# still asked, and only the owner's own voice can say yes.
_NOT_ASKED = re.compile(r"^\W*(?:(?:ok|okay|so|and|hey|jarvis|please|now|sir)\W+)*(?:who|whose|what|why|how|when|where|which|is|are|was|were|"
                        r"do|does|did|has|have|e-?mail|send|message|tell|write|remind|draft|text)\b", re.I)
_NO_GUEST = re.compile(r"\b(?:not|never|no longer|\w+n'?t)\b[^.?!]{0,24}\bguest\b", re.I)
_TAKE = re.compile(r"\b(?:take (?:away|back)|remove|revoke|cancel|withdraw|end)\b[^.?!]{0,40}\baccess\b|\bguest again\b|"
                   r"\b(?:make|treat|consider)\b[^.?!]{0,24}\bguest\b", re.I)
_GIVE = re.compile(r"\b(?:my|mine|same|full|all|complete|owner'?s?)\b[^.?!]{0,20}\baccess\b(?! to (?!everything|all\b|you\b|jarvis))|"
                   r"\baccess(?:ing)? (?:to )?(?:everything|all)\b|\buse everything\b|"
                   r"\b(?:is|as|\w+'s|also|be|make \w+)\b[^.?!]{0,16}\b(?:owner|admin\w*)\b(?! (?:of|at)\b)|"
                   r"\badd\b[^.?!]{0,40}\bas (?:an? )?(?:new |second |other |another )?user\b", re.I)


def wants_access(text: str, cards: list[dict]) -> bool | None:
    """Whether these words ask to give (True) or take back (False) the user's
    own access, for the one person they're about; None: neither."""
    if len(cards) != 1 or _NOT_ASKED.search(text):
        return None
    if _NO_GUEST.search(text):
        return True
    if _TAKE.search(text):
        return False
    return True if _GIVE.search(text) else None


def register(reg) -> None:
    mem = reg.memory
    reg.learn_voice = None          # set in voice mode, with a voiceprint (jarvis.py)
    reg.knows_voice = lambda pid: False

    def remember_person(name: str, relation: str = "", birthday: str = "", note: str = "", who: str = "") -> str:
        said, cards = mem.save_person(name, relation, birthday, note, who), mem.named(name, relation)
        if said.startswith("Saved") and len(cards) == 1:
            c, day = cards[0], ""
            if c["birthday"]:
                day = "Birthday " + time.strftime("%d %B", time.strptime(f"2000-{c['birthday']}", "%Y-%m-%d")).lstrip("0")
            reg.show("person", {"title": c["name"], "about": c["relation"], "lines": [day, c["notes"]]})
        return said

    def forget_person(name: str, relation: str = "") -> str:
        gone, answer = mem.forget_person(name, relation)
        for pid in gone:
            (mem.db_path.parent / "voices" / f"{pid}.npz").unlink(missing_ok=True)
        return answer

    def the_card(name: str):
        """This person's card (a new one if there's none), or what to ask."""
        cards = mem.named(name)
        if not cards:
            mem.save_person(name)
            cards = mem.named(name)
        if len(cards) != 1:
            return f"Which {name} is meant? Known: " + ", ".join(c["relation"] or "no relation" for c in cards)
        return cards[0]

    def who_is_meant(name: str = "", **_args) -> dict | None:
        """Before the user is asked: "Vishnavi" is Vaishnavi's card, heard a
        little wrong, and the question should name her."""
        names = {c["name"].lower(): c["name"] for c in mem.people()}
        if name.strip().lower() in names:
            return None
        close = difflib.get_close_matches(name.strip().lower(), list(names), n=2, cutoff=0.85)
        return {"name": names[close[0]]} if len(close) == 1 else None

    def trust_person(name: str, access: bool = True) -> str:
        if not access:
            cards = [c for c in mem.trusted() if c["name"].lower() == name.strip().lower()]
            for c in cards:
                mem.set_access(c["id"], False)
            return (f"Done: {cards[0]['name']} is a guest again." if cards else
                    f"{name} didn't have the user's access, so nothing changed.")
        if reg.learn_voice is None:
            return ("Not done: it goes by voice, so it needs voice mode and the user's own voiceprint first "
                    "(python jarvis.py --enrol-voice).")
        card = the_card(name)
        if isinstance(card, str):
            return card
        mem.set_access(card["id"], True)
        if reg.knows_voice(card["id"]):
            return (f"Done: from now on {card['name']}'s voice has the same access as the user's own, including "
                    "the steps that ask first. Only the user can give this to somebody or take it back.")
        reg.learn_voice(card["id"], card["name"])
        return SpokenAnswer(f"{card['name']} has your access from the moment I know their voice. "
                            f"{card['name']}, one question first.")

    def remember_voice(name: str) -> str:
        if reg.learn_voice is None:
            return ("Can't yet: knowing voices needs voice mode and the user's own voiceprint first "
                    "(python jarvis.py --enrol-voice).")
        card = the_card(name)
        if isinstance(card, str):
            return card
        reg.learn_voice(card["id"], card["name"])
        return SpokenAnswer(f"Of course. {card['name']}, one question first.")

    reg.add("remember_person", "Save or add to what you know about a person in the user's life: who they are to "
            "the user, their birthday, what they like. Use it, not remember, whenever the user tells you "
            "something about somebody ('Rahul is my brother', 'Anna's birthday is on 2 July').",
            obj({"name": s("Their name."),
                 "relation": s("Who they are to the user: brother, wife, colleague."),
                 "birthday": s("MM-DD, or YYYY-MM-DD only if the year was said."),
                 "note": s("Anything else that was said, as one short sentence."),
                 "who": s("Only after the user answered whether it's the same person as one you know.",
                          enum=["same", "new"])}, ["name"]), remember_person)
    reg.add("forget_person", "Delete a person's card and voice ('forget Rahul', 'delete his voice').",
            obj({"name": s("Their name."), "relation": s("Which one, if there are two of that name.")},
                ["name"]), forget_person)
    reg.add("remember_voice", "Learn to know a visitor by voice ('remember Rahul's voice'). They're beside the "
            "user; you ask them yourself and record a few sentences right after this.",
            obj({"name": s("Whose voice.")}, ["name"]), remember_voice)
    reg.add("trust_person", "Give somebody the same access as the user, by their voice: no longer a guest, but "
            "answered like the user, private things and all ('Vaishnavi isn't a guest, she's an owner too', "
            "'add her as a user with my access', 'she can use everything of yours'). The ONLY way to do that: "
            "remembering it changes nothing. Also takes it back ('make him a guest again').",
            obj({"name": s("Their name."),
                 "access": boolean("false to take the access back. Default true.")}, ["name"]), trust_person, precheck=who_is_meant)
