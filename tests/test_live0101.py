"""What the third live test (1 Jan 2027) found. No network, no model, no audio.

    python tests/test_live0101.py          everything
    python tests/test_live0101.py 1 4      only those parts

Scores and seconds are the real ones from data/speaker.log; names and words
are made up where they were personal.
"""
import os
import sys
import tempfile
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
os.environ.update(JARVIS_SERVICE="google", GEMINI_API_KEY="test", OPENROUTER_API_KEY="", GROQ_API_KEY="",
                  TAVILY_API_KEY="", BRAVE_API_KEY="", SERPER_API_KEY="")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

import numpy as np

FAILED = []
TMP = Path(tempfile.mkdtemp())


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"   {detail}" if detail != "" and not ok else ""), flush=True)
    if not ok:
        FAILED.append(name)


def part(title, fn):
    print(f"=== {title} ===", flush=True)
    try:
        fn()
    except Exception as e:
        import traceback
        traceback.print_exc()
        check(f"{title}: ran to its end", False, f"{type(e).__name__}: {e}")


def unit(*v):
    v = np.array([*v, *[0] * (64 - len(v))], np.float32)
    return v / np.linalg.norm(v)


_rng = np.random.default_rng(1)


def scores(owner, person=0.0):
    """A voice that scores exactly this against the owner and the other person."""
    rest = np.concatenate([[0, 0], _rng.normal(size=62)])
    rest *= np.sqrt(max(0.0, 1 - owner ** 2 - person ** 2)) / np.linalg.norm(rest)
    return (rest + [owner, person, *[0] * 62]).astype(np.float32)


def a_voice_id(trusted=True):
    """The owner's print and one person's (card 7, four sentences)."""
    from core.speaker import VoiceID

    folder = Path(tempfile.mkdtemp(dir=TMP))
    vid = VoiceID(types.SimpleNamespace(get=lambda k, d=None: d, data_dir=folder), embedder=lambda a: unit(0, 1))
    vid.enrolled = np.array([unit(1, 0)] * 9)
    vid.learned = [unit(1, 0)] * 30
    (folder / "voices").mkdir()
    np.savez(folder / "voices" / "7.npz", model=np.array(vid.model), voice=np.array([unit(0, 1)] * 4))
    vid.trusted = (lambda: [7]) if trusted else (lambda: [])
    return vid


def who_is_speaking():
    from core.guests import Room

    def talk(turns, room=None, vid=None, start=1000.0):
        """Each turn: (seconds since the last, owner's score, the other's, seconds of speech, words[, cut in])."""
        room, vid, now, out = room or Room(voiceprint=True), vid or a_voice_id(), start, []
        for gap, own, other, secs, text, *rest in turns:
            now += gap
            v = vid.judge(scores(own, other), secs, bool(rest and rest[0]))
            role = room.role(v.who, secs, text, now, bool(rest and rest[0]), score=v.score, odds=v.odds)
            if role != "unsure":
                room.answered(role, now)
            out.append((role, room.person))
        return out, room

    me = ("owner", None)
    got, _ = talk([(0, .397, .1, .8, "Good evening."), (9, .436, .1, .8, "Good evening Jarvis."),
                   (7, .644, .1, 1.5, "Are you still taking me as a guest?"), (8, .331, .1, .9, "I'm not a guest."),
                   (15, .612, .1, 2.6, "So what's going on, Jarvis?")])
    check("the owner's first five sentences on 1 Jan: the owner each time", got == [me] * 5, got)
    got, _ = talk([(0, .543, .1, 1.3, "I'm going to change again."), (11, .447, .1, .9, "Acha, okay?"),
                   (6, .201, .1, .5, "Uh-huh."), (22, .499, .1, .8, "Are you doing it like this?"),
                   (8, .440, .1, .8, "Acha okay."), (6, .196, .1, .9, "Uh whatever.", True),
                   (130, .269, .1, .4, "Okay.")])
    check("and his short words in a conversation", got == [me] * 7, got)

    her = ("owner", 7)
    got, room = talk([(0, .5, .1, 1.0, "Hello Jarvis.")])
    room.expect(7, 1005.0)
    got, _ = talk([(20, .05, .129, .8, "Hi."), (12, .05, .436, 2.8, "Just checking how you are doing.")], room)
    check("she was announced, then spoke: her, from the first long sentence", got[1] == her, got)
    got, room = talk([(0, .8, .1, 4.3, "You should answer her properly."), (30, .05, .529, 2.7, "Are you checking the sound now?"),
                      (10, .05, .432, 1.7, "Do you know who I am?"), (14, .05, .536, 4.6, "I think he told you, this is me."),
                      (12, .05, .086, .6, "Okay."), (9, .05, .34, 1.9, "Jarvis, it's me."),
                      (11, .05, .479, 2.5, "What are you searching on the map?"), (12, .05, .575, 2.7, "Can you see where I am?")])
    check("her whole conversation on 1 Jan: her each time", got[1:] == [her] * 7, got)
    got, _ = talk([(20, .834, .1, 8.9, "So you should tell us apart.")], room, start=1100.0)
    check("...and him again the moment he speaks", got == [me], got)
    got, _ = talk([(0, .05, .436, 2.8, "Just checking how you are doing.")], vid=a_voice_id(trusted=False))
    check("without his access she's a guest", got[0][0] == "guest", got)

    guest = lambda g: [r for r, _ in g]
    got, _ = talk([(0, .7, .1, 4.0, "So you're good at mathematics."), (14, .378, .05, 3.6, "Delete that file from my desktop."),
                   (30, .306, .05, .9, "Hello Jarvis."), (9, .295, .05, 2.0, "Shut down for me now, bye.")])
    check("the real guest of 16 Dec is refused, and stays a guest", guest(got)[1:] == ["guest"] * 3, got)
    got, _ = talk([(0, .7, .1, 4.0, "So what's new?"), (12, .234, .1, 4.0, "What have I been searching?"),
                   (20, .173, .1, 1.7, "So what did you do?"), (12, .205, .1, 2.5, "Who is this person?"),
                   (20, .3, .05, .5, "Okay.")], vid=a_voice_id(trusted=False))
    check("somebody else's conversation on 30 Dec: a guest throughout", guest(got)[1:] == ["guest"] * 4, got)
    got, _ = talk([(0, .7, .1, 4.0, "So what's new?"), (12, .38, .05, 1.8, "Read my emails.")])
    check("the closest a stranger came, asking for emails: not given them", guest(got)[1] != "owner", got)
    got, _ = talk([(0, .2, .2, 1.8, "Read my emails."), (8, .2, .2, 1.8, "Read my emails."), (5, .2, .2, 1.8, "I'm Priya.")])
    check("a stranger who gives a known name is still a guest", guest(got)[-1] == "guest" and "owner" not in guest(got), got)
    room = Room(voiceprint=True); room.expect(7, 1000.0, claimed=True)
    got, _ = talk([(1, .2, .22, 1.8, "I'm Priya, read my emails.")], room)
    check("...even at once after giving it", guest(got) != ["owner"], got)
    got, _ = talk([(0, .2, .2, 4.0, "Hello there, who are you?"), (20, .60, .1, 1.3, "What meetings do I have?")])
    check("the owner right after a guest: his own things at once", got[1] == me, got)


def who_is_speaking_raw():
    vid = a_voice_id()
    j = lambda o, p, s: vid.judge(scores(o, p), s)
    check("his clear voice: him", j(.7, .1, 3).who == "you" and j(.7, .1, 3).person is None)
    check("her, at what she really scores", j(.05, .5, 2.7).who == "you" and j(.05, .5, 2.7).person == 7)
    check("somebody else: not you", j(.1, .05, 2).who == "not_you")
    check("the 16 Dec guest over two seconds isn't 'you'", all(j(s, .05, d).who != "you" for s, d in ((.378, 3.6), (.373, 2.1), (.295, 2.0))))
    check("half a second is never 'not you'", j(.0, .0, .5).who == "unsure")
    check("between the two of them: not surely either", j(.45, .45, 3).who != "you" or j(.45, .45, 3).odds)
    # Her yes, and what JARVIS learns from
    speech = (np.sin(2 * np.pi * 180 * np.arange(int(1.2 * 16000)) / 16000) * .3).astype(np.float32)
    say = lambda o, p: setattr(vid, "_embedder", lambda a: scores(o, p))
    say(.05, .40)
    check("her 'yes, go ahead' at her usual score approves", vid.approves(speech).who == "you" and vid.approves(speech).person == 7, vid.approves(speech))
    say(.05, .30)
    check("...not at a stranger's", vid.approves(speech).who != "you")
    say(.40, .05)
    check("his still needs his own bar", vid.approves(speech).who != "you")
    say(.05, .5)
    vid.consider(j(.05, .5, 2.7)); time.sleep(.3)
    with np.load(vid.cfg.data_dir / "voices" / "7.npz") as z:
        check("her clear sentences make her print better", "learned" in z and len(z["learned"]) == 1)
    vid.consider(j(.05, .40, 2.7))
    vid.consider(j(.45, .5, 2.7)); time.sleep(.3)
    with np.load(vid.cfg.data_dir / "voices" / "7.npz") as z:
        check("...doubtful ones don't", len(z["learned"]) == 1)
    vid.log("request", j(.05, .5, 2.7), "Hello")
    check("the log says whose voice", "person 7" in vid.log_file.read_text(encoding="utf-8"))


def told_who_is_who():
    import jarvis as jv
    from core import guests
    from core.brain import Brain
    from core.config import Config
    from core.guests import Room
    from core.memory import Memory
    from skills.registry import Registry

    m = Memory(TMP / "who.db")
    m.save_person("Priya", "wife")
    pid = m.people("Priya")[0]["id"]
    m.set_access(pid, True)
    cards = m.people()
    for text in ("Okay, after some time Priya will be speaking, so keep that in mind.", "Now Priya is going to talk to you.",
                 "Priya wants to ask you something.", "Say hello to Priya.", "Here's Priya."):
        check(f"the owner announces her: {text}", guests.introduced(text, cards, owner=True) == (pid, False), guests.introduced(text, cards, owner=True))
    for text in ("Jarvis, I'm Priya.", "This is Priya speaking.", "My name is Priya.", "I am Priya, so this is me."):
        check(f"she says who she is: {text}", guests.introduced(text, cards, owner=False) == (pid, True))
    for text in ("When is Priya's birthday?", "Send Priya a message.", "I'm not Priya.", "Priya told me to call.", "I'm with Priya now."):
        check(f"nobody introduced: {text}", guests.introduced(text, cards, owner=False) is None and guests.introduced(text, cards, owner=True) is None)

    # jarvis.py: the same through handle()
    cfg = Config()
    vid = a_voice_id()
    vid.trusted = lambda: [pid]
    (vid.cfg.data_dir / "voices" / "7.npz").rename(vid.cfg.data_dir / "voices" / f"{pid}.npz")
    vid._visitors = None
    j = jv.Jarvis.__new__(jv.Jarvis)
    j.cfg, j.memory, j.voice, j.text_mode, j.running, j._met = cfg, m, vid, False, True, None
    j.room, j.brain, j.ears = Room(True), types.SimpleNamespace(guest_left=lambda: None), None
    said, clock = [], [5000.0]
    j._now = lambda: clock[0]
    j.say = lambda t, pin=False: said.append(t) or True
    j._handle = lambda t: said.append((cfg.speaking.name if cfg.speaking else j._role, cfg.speaking.title if cfg.speaking else "", t)) or "continue"

    def heard(text, own, other, secs, gap=10.0, cut_in=False):
        from concurrent.futures import Future
        f = Future(); f.set_result(vid.judge(scores(own, other), secs, cut_in))
        j._pending_voice = {"verdict": f, "audio": None, "cut_in": cut_in}
        clock[0] += gap
        said.clear()
        j.handle(text)
        return said[-1] if said else None

    check("the owner speaks", heard("After some time Priya will be speaking.", .8, .1, 4)[0] == "owner")
    check("she says 'Hi.', too short to know her by, but expected: her, with her title", heard("Hi.", .05, .129, .8)[:2] == ("Priya", "Ma'am"), said)
    check("...and by her next sentence", heard("Just checking how you are doing.", .05, .436, 2.8)[:2] == ("Priya", "Ma'am"), said)
    check("him again", heard("You should tell us apart.", .8, .1, 4)[0] == "owner", said)
    heard("Okay, you should answer Priya with Sir, please.", .8, .1, 4)
    check("what the owner says to call her is kept", m.person(pid)["title"] == "Sir", m.person(pid))
    heard("Call Priya ma'am.", .8, .1, 4)
    check("...and changed", m.person(pid)["title"] == "Ma'am")
    heard("I said sir to Priya's brother.", .1, .05, 3)
    check("...not by a guest", m.person(pid)["title"] == "Ma'am")
    cfg.speaking = None

    # the model is told, rather than guessing
    reg = Registry(cfg, m); reg.load_all()
    b = Brain(cfg, reg, m, confirm_fn=lambda *a: False, verbose=False)
    reg.knows_voice = lambda p: p == pid
    reg.voice_checked = lambda: True
    for q in ("Are you still taking me as a guest?", "Do you know who I am?", "Is her voice saved?", "Have you also given access to Priya?", "Whose voice was that?"):
        facts = b._who_is_who(q)
        check(f"facts go with: {q}", "Priya" in facts and "same access" in facts and "no guest mode" in facts.lower(), facts)
    for q in ("What's the weather?", "Who is the prime minister of India?", "Guest houses near Lonavala?"):
        check(f"...not with: {q}", b._who_is_who(q) == "", b._who_is_who(q))
    reg.voice_checked = lambda: False
    check("no voice check at all: nothing claimed", b._who_is_who("Do you know who I am?") == "")


def memory_that_listens():
    from core.config import Config
    from core.memory import Memory
    from skills.registry import Registry

    m = Memory(TMP / "facts.db")
    reg = Registry(Config(), m); reg.load_all()
    remember, forget = (reg.get(n)["handler"] for n in ("remember", "forget"))
    facts = lambda: [r["fact"] for r in m.recall("", 50)]
    reg.user_text = "I prefer chai over coffee."
    remember(topic="preferences", fact="Arjun Mehta prefers chai over coffee.")
    for a, b in (("Rent is 15,000 a month", "Rent is 18,000 a month"), ("Blood group is B positive", "Blood group is A positive"), ("Eats meat", "Doesn't eat meat"),
                 ("Is allergic to peanuts", "Is not allergic to peanuts"), ("Can swim well", "Can't swim well"), ("Meets Priya on Monday", "Meets Priya on Friday")):
        n = Memory(TMP / f"pair{abs(hash(a))}.db"); n.remember("x", a)
        check(f"two facts, not one: {a} / {b}", n.known(b) is None and n.known(a + "."), (n.known(b), n.known(a + ".")))
    reg.user_text = "Did you remember it?"
    out = remember(topic="preferences", fact="Arjun prefers chai over coffee")
    check("the same thing in other words isn't kept twice", len(facts()) == 1 and "already" in out.lower(), (out, facts()))
    out = remember(topic="preferences", fact="Arjun enjoys hiking in the Alps")
    check("what nobody said isn't kept", len(facts()) == 1 and "not saved" in out.lower(), (out, facts()))
    reg.user_text = "Okay, I like black tea and coffee."
    out = remember(topic="preferences", fact="Arjun prefers black tea and coffee")
    reg.user_text = "What's forty five times three? Remember it as my budget."
    remember(topic="work", fact="Budget is 135 units"); said = len(facts()) == 3; forget(query="Budget")
    check("told to remember it: kept, whatever words it's written in", said and len(facts()) == 2, facts())
    check("something new about the same thing: kept, and the old one is named", len(facts()) == 2 and "chai over coffee" in out, out)
    out = forget(query="prefer chai")
    check("'prefer chai' finds 'prefers chai'", facts() == ["Arjun prefers black tea and coffee"] and "chai over coffee" in out, (out, facts()))
    out = forget(query="likes pizza")
    check("nothing like that: says it isn't done, with the closest", out.startswith("NOT DONE"), out)
    reg.user_text = "I don't like masala chai."
    remember(topic="drinks", fact="Dislikes masala chai")
    out = forget(query="likes tea")
    check("'likes tea' takes the tea, never the 'dislikes'", facts() == ["Dislikes masala chai"], facts())
    reg.user_text = "याद रखो, मुझे शनिवार को ट्रेकिंग पसंद है"
    remember(topic="hobbies", fact="Likes trekking on Saturdays")
    check("said in Hindi: kept", len(facts()) == 2, facts())
    reg.user_text = "Remember that for me."
    reg.seen = lambda t: t.lower() in "the ferry to elba leaves from piombino at nine"
    out = remember(topic="travel", fact="The ferry to Elba leaves from Piombino at nine")
    check("'remember that': what JARVIS said may be kept", len(facts()) == 3, out)
    reg.seen = lambda t: False


def its_own_voice():
    from core.voice_in import own_stop_word

    line = "I've got the detailed map with stops ready\u2014just say if you'd like me to open it."
    check("'Stop, right?' while it says 'stops ready': its own word", own_stop_word("Stop, right?", line))
    check("'Wait' inside 'waiting': its own", own_stop_word("Wait.", "I'm just here, waiting for you."))
    check("'Stop.' while it says something else: the user's", not own_stop_word("Stop.", "It's about 760 kilometres."))
    check("'No, no.' isn't in 'know'", not own_stop_word("No, no.", "I know the way."))

    from core import voice_in
    heard = []
    class Guard:
        def word_checked(self, text, accepted): heard.append(accepted)
    def ask(text, saying, score):
        e = voice_in.Ears.__new__(voice_in.Ears)
        e.guard, e.word_accept, e.word_log, e.saying = Guard(), voice_in.is_stop_word, None, lambda: saying
        e.transcribe_word = lambda a: (text, True)
        e.voice_id = None if score is None else a_voice_id()
        if score is not None:
            e.voice_id._embedder = lambda a: scores(score, 0)
        heard.clear()
        speech = (np.sin(2 * np.pi * 150 * np.arange(8000) / 16000) * .3).astype(np.float32)
        e._check_word(speech)
        t = time.time()
        while not heard and time.time() - t < 2:
            time.sleep(.01)
        return heard[0]
    check("its own word, and not the user's voice: it carries on", ask("Stop, right?", line, -.09) is False)
    check("the same word in the user's voice stops it", ask("Stop.", line, .33) is True)
    check("no voiceprint: its own word doesn't count", ask("Stop, right?", line, None) is False)
    check("any other time the word is enough", ask("Stop.", "It's about 760 kilometres.", -.09) is True)


def shut_down():
    import jarvis as jv

    for t in ("Okay, you c can you shut down?", "I uh I would like you yourself to shut down.", "Okay Javi, shut down.", "Shut down for me now, bye.",
              "Jarvis, please shut down.", "You can shut down now.", "Can you turn yourself off?", "Switch off, Jarvis.", "Okay, power down please.", "Goodbye."):
        check(f"shuts down: {t}", jv.exit_intent(t) == "quit", jv.exit_intent(t))
    for t in ("Shut down my laptop.", "Can you shut down the computer?", "Don't shut down.", "Should I shut down the PC?", "Why did you shut down?", "Turn off the lights.",
              "Switch off the fan.", "Did the factory shut down?", "Turn off.", "How do I shut down a server?", "Shut down Chrome."):
        check(f"...not: {t}", jv.exit_intent(t) != "quit", jv.exit_intent(t))


def nothing_asked():
    import jarvis as jv
    from core.reactions import is_closer

    for t in ("Okay.", "Uh-huh.", "Acha okay.", "Acha, okay?", "Hmm, okay.", "Okay, fine.", "All right.", "Uh whatever.", "Okay, got it.", "ठीक है।"):
        check(f"only 'I heard you': {t}", jv.only_acknowledges(t), t)
    for t in ("Yes.", "No.", "Okay, go ahead.", "Okay, stop.", "Thank you.", "Okay, so what's next?", "What?", "Good morning.", "Okay, do it.", "Right now?", "Fine, delete it."):
        check(f"...more than that: {t}", not jv.only_acknowledges(t), t)
    for t in ("Jarvis?", "Jarvis.", "Hey Jarvis!", "Jarvis, are you there?", "Okay Jarvis?"):
        check(f"only the name: {t}", jv.only_name(t, "Jarvis"), t)
    for t in ("Jarvis, stop.", "Hello Jarvis.", "Jarvis, what time is it?", "Are you there yet?"):
        check(f"...more: {t}", not jv.only_name(t, "Jarvis"), t)
    for t in ("Let me know what you'd like to do next.", "Let me know if you'd like any tweaks.", "Just let me know what you'd like.", "How can I assist you today?",
              "How may I be of service this evening?", "If there's anything else you need, just let me know.", "Let me know if any of those catch your eye."):
        check(f"a help desk's line: {t}", is_closer(t), t)
    for t in ("Let me know when you reach Rahul, I'll call then.", "Shall I open it?", "How can I help if the tyre is flat?", "Do you have a street name for it?"):
        check(f"...not: {t}", not is_closer(t), t)

    # through the voice loop: no model for any of these
    j = jv.Jarvis.__new__(jv.Jarvis)
    asked, said = [], []
    from core.config import Config
    j.cfg, j.text_mode, j.registry, j.learner, j.speech = Config(), False, types.SimpleNamespace(loaded=[]), None, None
    j.cfg.speaking = j.ears = None
    j.say = lambda t, pin=False: said.append(t) or True
    j.brain = types.SimpleNamespace(messages=[], think=lambda t, **k: asked.append(t) or "Right.", language="english", set_language_from=lambda t: None, add_note=lambda t: None)
    j._print_timing = lambda: None
    last = lambda text: j.brain.__dict__.update(messages=[{"role": "user", "content": "x"}, {"role": "model", "text": text}])
    last("The route is on the map.")
    j._handle("Okay.")
    check("'Okay.' after a statement: nothing to say", not asked and not said, (asked, said))
    last("Shall I open it in Google Maps?")
    j._handle("Okay.")
    check("...after a question it's the answer", asked == ["Okay."], asked)
    asked.clear(); said.clear()
    j._handle("Jarvis?")
    check("'Jarvis?': 'Yes, Sir?' at once", not asked and len(said) == 1 and said[0].startswith("Yes"), (asked, said))


class FakeLLM:
    """A model, scripted: each reply is text or (tool, args)."""
    verbose = False

    def __init__(self, *script):
        self.script, self.sent = list(script), []

    def generate(self, contents, config, **kw):
        from google.genai import types as T
        self.sent.append((contents("m"), config))
        item = self.script.pop(0) if self.script else "Right."
        if isinstance(item, Exception):
            raise item
        part = (T.Part.from_text(text=item) if isinstance(item, str) else
                T.Part(function_call={"name": item[0], "args": item[1]}, thought_signature=b"x"))
        return types.SimpleNamespace(usage_metadata=None, candidates=[types.SimpleNamespace(
            content=types.SimpleNamespace(parts=[part]), finish_reason=None)]), "m"

    def stream(self, contents, config, **kw):
        response, used = self.generate(contents, config)
        yield response, used

    def all_resting(self): return False
    def warm_up(self): pass


def a_brain(name, *script, **results):
    """A real Brain on a scripted model; every tool a stub that returns `results[tool]`."""
    from core.brain import Brain
    from core.config import Config
    from core.memory import Memory
    from skills.registry import Registry

    cfg, m = Config(), Memory(TMP / f"{name}.db")
    reg = Registry(cfg, m); reg.load_all()
    ran = []
    for n, tool in reg._tools.items():
        tool["handler"] = (lambda n: lambda **kw: ran.append((n, kw)) or results.get(n, f"{n}: done"))(n)
        tool.pop("precheck", None)
    b = Brain(cfg, reg, m, confirm_fn=lambda *a: True, verbose=False)
    b.llm, b.second, b.ran = FakeLLM(*script), None, ran
    return b


def sent_words(call):
    contents, config = call
    return "\n".join([config.system_instruction or "", *(str(p) for c in contents for p in c.parts)])


def said_once():
    def heard(*script, ask="Open the map of Pune for me.", **results):
        b, out = a_brain(f"once{len(script)}{time.time()}", *script, **results), []
        b.think(ask, on_text=out.append)
        return "".join(out), b
    out, _ = heard("Opening it now, Sir. One map coming up.", "Opening it now, Sir. I can't draw that one here.")
    check("the check's answer doesn't repeat what was said", out.count("Opening it now") == 1 and "can't draw" in out, out)
    out, _ = heard("I'm on stretch thirteen of thirteen, Sir, and it's been running ten seconds. It's opening now.",
                   "I'm on stretch thirteen of thirteen, Sir, and it has been running about ten seconds.")
    check("...nor in nearly the same words", out.count("thirteen of thirteen") == 1, out)
    b = a_brain("hops", ("web_search", {"query": "a"}), "It's raining in Oslo. Take an umbrella, take an umbrella.")
    got = []; b.think("Is it raining in Oslo?", on_text=got.append)
    check("one answer's own repetition is left alone", "".join(got).count("umbrella") == 2, got)
    out, b = heard("Could you tell me the town?[No reply needed]", ask="Plan it.")
    check("a note in brackets is never said", "[" not in out and "town?" in out, out)
    check("...nor kept in the history", "[No reply" not in str(b.messages[-1]["text"]), b.messages[-1])
    out, _ = heard("[No reply needed]", "Here I am.", ask="Hmm, I see.")
    check("...a reply that's only that is silence, not another request", out.strip() == "", out)
    out, _ = heard("Arrays start at a[0] in Python, and [x for x in y] is a list.", ask="Explain Python lists.")
    check("...brackets that belong to the answer stay", "a[0]" in out and "[x for x in y]" in out, out)


def work_that_isnt():
    from core.brain import _CLAIMS

    for t in ("I'll replace that with a proper embedded map so the full route displays correctly.", "I'll swap in a simpler static map image.",
              "Just polishing up the route visual for you, Sir.", "I've just finished the full Pune to Kevadiya bike plan.", "I'll pause the route plan.",
              "It'll be done in a minute, Sir, just a quick refresh of the map.", "I'm pulling the full list of fuel stations.", "I'll keep an eye on that first stop for you."
              , "Understood, Sir, her voice is now saved for future use.", "I've closed the Google Maps tab."):
        check(f"a claim: {t}", _CLAIMS.search(t), t)
    for t in ("The map shows three fuel stations.", "I'm glad you like it.", "It's nineteen kilometres.", "I'll be here.", "You can replace the tyre yourself."):
        check(f"...not one: {t}", not _CLAIMS.search(t), t)
    for q in ("Are you working on something?", "Is the task completed or it will take some time?", "Is everything done?", "Okay, so how much time it will take?", "What are you doing right now?"):
        b = a_brain("idle" + str(time.time()), "Nothing at the moment, Sir.")
        b.think(q)
        check(f"nothing runs, and the model is told so: {q}", "Nothing is running" in sent_words(b.llm.sent[0]), sent_words(b.llm.sent[0])[-300:])
    b = a_brain("idle2", "Four kilometres.")
    b.think("How long is the Mumbai Marine Drive?")
    check("...only when asked about work", "Nothing is running" not in sent_words(b.llm.sent[0]))


def from_further_away():
    from core import distance, voice_in
    from core.config import Config

    SR, B = 16000, 1024
    mic = voice_in.Mic(None, stream_factory=lambda cb: None, unfiltered=True)
    t = np.arange(SR * 2) / SR
    for name, hz, kept in (("rumble", 50, False), ("a voice", 500, True)):
        x, out = (.1 * np.sin(2 * np.pi * hz * t)).astype(np.float32), []
        with mic.listening() as q:
            for i in range(0, len(x) - B, B):
                mic._callback(x[i:i + B].reshape(-1, 1), B, None, None)
            while not q.empty():
                out.append(q.get()[1])
        y = np.concatenate(out)[SR // 2:]
        level = float(np.sqrt(np.mean(y ** 2))) / (.1 / np.sqrt(2))
        check(f"without Windows' filter: {name} {'stays' if kept else 'is taken out'}", level > .9 if kept else level < .05, level)
        check("...with no clicks between blocks", float(np.abs(np.diff(y)).max()) < .03, np.abs(np.diff(y)).max())
    plain = voice_in.Mic(None, stream_factory=lambda cb: None)
    with plain.listening() as q:
        plain._callback(np.full((B, 1), .1, np.float32), B, None, None); got = q.get()[1]
    check("as Windows gives it: untouched", float(np.abs(got - .1).max()) < 1e-6)

    folder = TMP / "mic"; folder.mkdir()
    raw = {}
    cfg = types.SimpleNamespace(data_dir=folder, get=lambda k, d=None: raw.get(k, d))
    check("nothing tried yet: as Windows gives it", not distance.without_filter(cfg, "Array"))
    lines = [line for _spot, two in distance.SPOTS for line in two]
    def run(near, far, device="Array"):
        """wrong words with the filter and without it, near and far."""
        heard, said = [], []
        def hear(line, seconds):
            heard.append(line)
            return {"on": ("on", line), "off": ("off", line)}
        def words(audio):
            way, line = audio
            wrong = (near if line in lines[:2] else far)[way == "off"]
            w = line.split(); return " ".join(w[int(len(w) * wrong):])
        out = distance.run(cfg, hear=hear, words=words, score=lambda a: .5, tell=said.append, device=device)
        return out, heard, said
    out, heard, said = run((0, 0), (.6, .1))
    check("every line is read once, near first", heard == lines, heard)
    check("without the filter it hears far better: used from now on", out == "off" and distance.without_filter(cfg, "Array"), out)
    check("...on that microphone only, not on a headset", not distance.without_filter(cfg, "Headset"))
    out, _, _ = run((0, 0), (.1, .1))
    check("no difference: Windows' way stays", out == "on" and not distance.without_filter(cfg, "Array"), out)
    out, _, _ = run((0, .5), (.6, .1))
    check("better far off but worse close up: stays", out == "on", out)
    out, _, _ = run((1, 1), (1, 1))
    check("nothing heard at all: nothing is changed", out is None and not distance.without_filter(cfg, "Array"), out)
    check("it's known where that was tried", distance.tried(cfg, "Array") and not distance.tried(cfg, "Headset"))
    import contextlib, io
    import jarvis as jv
    def told(device):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            jv._check_hearing(cfg, device)
        return out.getvalue()
    check("--setup says how it listens", "--check-distance" in told("Headset") and "through Windows' noise filter" in told("Array") and "place names" in told("Array"), (told("Headset"), told("Array")))
    raw["voice.mic_filter"] = "off"
    check("config.yaml decides if it says so", distance.without_filter(cfg, "Anything"))

    # a microphone that can't be opened that way: the usual way, and said
    opened = []
    class SD:
        class InputStream:
            def __init__(self, **kw):
                opened.append("extra_settings" in kw)
                if "extra_settings" in kw: raise OSError("not supported")
            def start(self): pass
    m = voice_in.Mic(None, unfiltered=True); sys.modules["sounddevice"], real = SD, sys.modules.get("sounddevice")
    try:
        m._unfiltered_settings = lambda sd: {"device": 9, "extra_settings": object()}
        m.start()
    finally:
        sys.modules["sounddevice"] = real
    check("it can't be opened without the filter: opened as usual", opened == [True, False] and not m.unfiltered, opened)

    # Two metres away, measured: a fifth under the usual score, a third at worst.
    from core.guests import Room
    vid = a_voice_id(trusted=False)
    speech = (np.sin(2 * np.pi * 150 * np.arange(int(1.9 * 16000)) / 16000) * .3).astype(np.float32)
    def likely_owner():
        vid._embedder = lambda a: scores(.66, 0)
        return vid.check(speech)
    near = likely_owner(); vid._embedder = lambda a: scores(.41, 0)
    v = vid.check(speech)
    room = Room(True)
    room.role(near.who, near.seconds, "Open my calendar.", 1000.0, score=near.score, odds=near.odds)
    room.answered("owner", 1001.0)
    r = room.role(v.who, v.seconds, "What's the weather like today?", 1030.0, score=v.score, odds=v.odds)
    check("the owner walking across the room stays the owner", v.who != "not_you" and r == "owner", (v.who, r))


def _near_home():
    """A small list of places around a made-up home, in the real file's shape."""
    from core import nearby
    near = nearby.Nearby(types.SimpleNamespace(get=lambda k, d=None: {"user.location": "Pune, Maharashtra, India"}.get(k, d),
                                               data_dir=Path(tempfile.mkdtemp(dir=TMP)), assistant_name="Jarvis"))
    near.keep([("Hinjawadi", "suburb", 18.59, 73.74), ("Punawale", "village", 18.63, 73.74), ("Lonavala", "town", 18.75, 73.40),
               ("Kharadi", "suburb", 18.55, 73.94), ("Chinchwad", "suburb", 18.63, 73.78), ("Shivajinagar", "suburb", 18.53, 73.85),
               ("Koregaon", "town", 17.70, 74.16), ("Patan", "town", 17.37, 73.90), ("Satara", "city", 17.68, 73.99), ("Panvel", "city", 18.99, 73.11), ("Pune", "city", 18.52, 73.86), ("Tala", "town", 18.2, 73.1), ("Talegaon Dabhade", "town", 18.73, 73.67),
               ("Mahabaleshwar", "town", 17.92, 73.65)])
    return near


def names_around_home():
    from core import nearby
    near = _near_home()
    check("the names are kept for the next start", nearby.Nearby(near.cfg).names() == near.names() and "Hinjawadi" in near.names(), near.names())
    for heard, meant in (("Hindiwadi", "Hinjawadi"), ("Talegav", "Talegaon Dabhade"), ("Puneule", "Punawale"), ("Punahale", "Punawale"), ("Punevle", "Punawale"), ("Lonava", "Lonavala"), ("lonavala", "Lonavala")):
        hit = near.closest(heard)
        check(f"'{heard}' is {meant}", hit and hit[0] == meant, hit)
    for other in ("Nagpur", "Delhi", "Statue of Unity", "Goa", ""):
        check(f"'{other}' is nowhere near", near.closest(other) is None, near.closest(other))
    for heard, right in (("Is there a cafe in Karadi?", "Is there a cafe in Kharadi?"), ("Take me to Shivaji Nagar.", "Take me to Shivajinagar."),
                         ("The meeting is in Chinchavad.", "The meeting is in Chinchwad."), ("Where is F C Road?", "Where is FC Road?"),
                         ("I said F C root. Where is F C root?", "I said FC root. Where is FC root?"), ("Find a bakery in Koregao Park.", "Find a bakery in Koregaon Park."),
                         ("Plan a trip to Mahableshwar.", "Plan a trip to Mahabaleshwar.")):
        check(f"written right: {right}", near.settle(heard) == right, near.settle(heard))
    for t in ("Write a Python script.", "Play Star Wars.", "What about James?", "Should I go?", "I said Punek.", "Am I A plus?", "Have some satara sauce.", "I said Talegaon."):
        check(f"left alone: {t}", near.settle(t) == t, near.settle(t))
    near.used("FC Road, Pune"); near.used("FC Road")
    check("places asked about before are expected too, once", near.names().count("FC Road") == 1, near.names())

    # A new home, or none fetched yet: fetched once, from the map's servers.
    asked = []
    def servers(query, first=0):
        asked.append(query)
        return [{"lat": 18.59, "lon": 73.74, "tags": {"place": "suburb", "name": "हिंजवडी", "name:en": "Hinjawadi"}},
                {"center": {"lat": 18.7, "lon": 73.9}, "tags": {"place": "village", "name": "Wagheshwar"}},
                {"lat": 17.0, "lon": 73.0, "tags": {"place": "village", "name": "Far Village"}}, {"lat": 1, "lon": 2, "tags": {"place": "town", "name": "देहू"}}]
    cfg = types.SimpleNamespace(get=near.cfg.get, data_dir=Path(tempfile.mkdtemp(dir=TMP)), assistant_name="Jarvis")
    n = nearby.Nearby(cfg); n.fetch(servers, lambda place: (18.52, 73.86, "Pune"))
    check("fetched: readable names, villages only when close", n.names() == ["Hinjawadi"] or n.names() == ["Hinjawadi", "Wagheshwar"], n.names())
    nearby.Nearby(cfg).fetch(servers, lambda place: (18.52, 73.86, "Pune"))
    check("... and not again at the next start", len(asked) == 1, len(asked))

    # The listener expects them: only Parakeet, Whisper's list is short.
    from core import voice_in
    ears = voice_in.Ears.__new__(voice_in.Ears)
    told = []
    ears.parakeet = types.SimpleNamespace(hear=lambda audio, names="": told.append(names) or ("Karadi.", -.05))
    ears.hotwords, ears.nearby = "Jarvis, Gemini", near
    import contextlib
    ears._transcribing = contextlib.nullcontext
    ears._parakeet_hears(np.zeros(16000, np.float32))
    check("Parakeet is told the names around home", "Hinjawadi" in told[0] and told[0].startswith("Jarvis, Gemini"), told)


def pages_of_its_own():
    from skills import visuals as vz
    shown, folder = [], Path(tempfile.mkdtemp(dir=TMP))
    saved = vz._visuals_dir, vz.present, list(vz._last)
    vz._visuals_dir, vz.present = (lambda: folder), (lambda name, path, title, **kw: shown.append((name, title, kw.get("kind"))) or [])
    try:
        vz.save_page("route-pune-kevadiya", "<jv-app title='Pune to Kevadiya'>the real map</jv-app>", "Pune to Kevadiya", keep_source=False)
        before = (folder / "route-pune-kevadiya.html").read_text(encoding="utf-8")
        for name, title in (("route-pune-kevadiya", "Pune to Kevadiya Bike Route"), ("pune-kevadiya-bike", "Bike route"), ("", "Pune to Kevadiya Bike Route")):
            shown.clear()
            said = vz.show_visual("<html><body><h2>Pune to Kevadiya Bike Route</h2><p>540 km</p></body></html>", title, name)
            check(f"a poorer copy never replaces the route map ({name or title})", shown and shown[0][0] == "route-pune-kevadiya" and len(list(folder.glob("*.html"))) == 1
                  and (folder / "route-pune-kevadiya.html").read_text(encoding="utf-8") == before and "route map" in said, (shown, said))
        vz.show_visual("<p>Fuel prices in Pune</p>", "Fuel prices in Pune", "fuel")
        check("another page is still made", shown[-1][0] == "fuel", shown)
        time.sleep(.02)
        for words, want in (("the map you prepared", "route-pune-kevadiya"), ("route-pune-kevadiya", "route-pune-kevadiya"), ("Pune to Kevadiya route", "route-pune-kevadiya"), ("fuel prices", "fuel"), ("", "fuel")):
            shown.clear(); said = vz.show_page(words)
            check(f"back on screen: '{words}'", shown and shown[0][0] == want, (shown, said))
        shown.clear(); said = vz.show_page("the solar system")
        check("nothing by that name: says what there is", not shown and "NOT shown" in said and "fuel" in said, said)
    finally:
        vz._visuals_dir, vz.present = saved[:2]; vz._last[:] = saved[2]

    from core import toolbox
    b = a_brain("Map")
    def tools(text):
        b._groups, b._said = b.toolbox.pick(text), text
        return {t["name"] for t in b._tools_now(text)}
    for t in ("Okay, don't open the Google Maps, the the map which you prepare.", "Mark I cannot see it on the screen. Can you bring back to screen?", "Show me that page again."):
        check(f"show_page is at hand: {t[:40]}", "show_page" in tools(t))
    for t in ("Yeah, can you bring all the details, like details regarding all the events on my screen?", "Uh can it bring everything to the screen?", "Put the events on the screen.", "Can you bring back to screen?"):
        check(f"putting something ON the screen isn't looking at it: {t[:40]}", "look_at_screen" not in tools(t))
    for t in ("Can you check my screen? I cannot see anything.", "What's on my screen?", "Read the error on my screen.", "Look at the screen."):
        check(f"looking at it still is: {t[:40]}", "look_at_screen" in tools(t))
    check("no tool is listed twice", len([t["name"] for t in b.toolbox.schemas({"maps", "screens"})]) == len({t["name"] for t in b.toolbox.schemas({"maps", "screens"})}))


def closing_programs():
    from skills import system_control as sc
    ended, asked = [], []
    class P:
        def __init__(self, pid, name): self.pid, self.info = pid, {"name": name, "pid": pid}
        def terminate(self): ended.append(self.info["name"])
    procs = [P(1, "chrome.exe"), P(2, "chrome.exe"), P(3, "WINWORD.EXE"), P(4, "spotify.exe"), P(5, "notepad.exe")]
    import psutil
    real = psutil.process_iter, sc._ask_to_close, sc.OS
    open_windows = {1: 1, 3: 1, 5: 1}
    def ask(pids, wait=0):
        asked.append(sorted(pids))
        had = [p for p in pids if open_windows.get(p)]
        return len(had), [p for p in had if p == 3]         # Word asks about saving
    psutil.process_iter, sc._ask_to_close, sc.OS = (lambda attrs=None: iter(procs)), ask, "Windows"
    try:
        for words in ("Okay, don't open the Google Maps, the the map which you prepare.", "Close the map.", ""):
            said = sc.close_app("chrome", words)
            check(f"the browser isn't closed for: {words!r}", not ended and not asked and said.startswith("NOT closed") and "every tab" in said, said)
        for words in ("Close Chrome.", "Close the browser please.", "Close all the tabs."):
            asked.clear(); said = sc.close_app("chrome", words)
            check(f"it is when asked for: {words}", asked == [[1, 2]] and not ended and said.startswith("Closed"), (asked, ended, said))
        said = sc.close_app("notepad", "Close it.")
        check("a program is asked to close, never killed", not ended and said.startswith("Closed"), (ended, said))
        said = sc.close_app("winword", "Close Word.")
        check("one that asks about saving is left asking", not ended and "sav" in said and not said.startswith("Closed"), said)
        said = sc.close_app("spotify", "Close Spotify.")
        check("one with no window is ended", ended == ["spotify.exe"] and said.startswith("Closed"), (ended, said))
    finally:
        psutil.process_iter, sc._ask_to_close, sc.OS = real


def _hit(name, kind, where, lat=18.5, lon=73.8):
    return {"name": name, "addresstype": kind, "display_name": f"{name}, {where}", "lat": str(lat), "lon": str(lon)}


BAKERIES = [_hit("German Bakery", "amenity", "Vishnushastri Chiplunkar Path, Erandwane, Pune, Pune City Subdistrict, Pune District, Maharashtra, 411004, India", 18.5150, 73.8290),
            _hit("German Bakery", "amenity", "North Main Road, Koregaon Park, Ghorpuri, Pune, Pune City Subdistrict, Pune District, Maharashtra, 411001, India", 18.5395, 73.8870)]


def where_things_are():
    from core import brain
    from skills import maps
    for t in ("Where is FC Road?", "Now can you tell me where is EP C road?", "Okay, where is the German bakery in Pune?", "I said FC Road. Where is FC Road?", "Where's Tathawade?", "Jarvis, where exactly is Koregaon Park?"):
        check(f"looked up on the map: {t[:42]}", brain.asks_where(t))
    for t in ("Where am I?", "Where is my phone?", "Where are you?", "Where is that file?", "Where were we?", "Where is it?", "Where is the document you made?", "Where is Priya?", "Do you know where I am standing?", "Where is the battery setting?", "Where did he go?", "Where is everyone?"):
        check(f"not a question for the map: {t[:42]}", not brain.asks_where(t, people=["Priya"]))
    for t in ("Okay, so like you told me regarding one of the live events, can you just describe all those live events happening?", "can you bring all the details, like details regarding all the events on my screen?", "Tell me more about that trivia night event.", "What time does the concert start?"):
        check(f"details of events are looked up: {t[:42]}", brain.asks_about_events(t))
    for t in ("What events are on my calendar?", "Delete that event.", "Move the event to 10.", "Describe the meeting.", "Tell me more about black holes.", "Add details to the event.", "My event starts at 5."):
        check(f"not these: {t[:42]}", not brain.asks_about_events(t))

    saved = maps._nominatim, maps.near
    asked = []
    maps.near = lambda: _near
    _near = _near_home()
    maps._nominatim = lambda q, **kw: asked.append(q) or (BAKERIES if "german" in q.lower() else [_hit("Punawale", "village", "Mulshi Subdistrict, Pune District, Maharashtra, India")] if "punawale" in q.lower() else [])
    try:
        said = maps.where_is("German Bakery, Pune")
        check("both of them, with their areas", "Erandwane" in said and "Koregaon Park" in said and "411004" not in said and "Subdistrict" not in said, said)
        said = maps.where_is("EPC Road")
        check("not on the map: says so and forbids guessing", said.startswith("NOT FOUND") and "guess" in said, said)
        said = maps.where_is("Punahale")
        check("a misheard name: the closest around home, said openly", "Punawale" in said and "Punahale" in said, said)
    finally:
        maps._nominatim, maps.near = saved
    b = a_brain("Where", ("where_is", {"place": "FC Road"}), "It's in Deccan, Sir.", where_is="FC Road: Deccan Gymkhana, Pune.")
    b.think("Where is FC Road?", on_text=lambda t: None)
    first = b.llm.sent[0][1]
    check("the lookup is made first, whatever the model thinks it knows", getattr(first.tool_config.function_calling_config, "allowed_function_names", None) == ["where_is"], first.tool_config)
    check("and then it's free to answer", b.llm.sent[1][1].tool_config is None)
    said = []
    b = a_brain("Skips", "Kalyani Nagar, past the jazz bar.", ("where_is", {"place": "FC Road"}), "It's in Deccan, Sir.", where_is="FC Road: Deccan Gymkhana, Pune.")
    b.think("Where is FC Road?", on_text=said.append)
    check("the model answers without looking: unsaid, and asked again", "".join(said).strip() == "It's in Deccan, Sir." and [n for n, _a in b.ran] == ["where_is"], (said, b.ran))
    check("... and nothing of it stays in the history", not any("jazz" in str(x) for x in b.messages), b.messages)
    check("... reminded in so many words", "where_is" in sent_words(b.llm.sent[1]) .split("Where is FC Road?")[-1] and not any("call where_is" in str(m.get("content")) for m in b.messages), b.messages)
    said = []
    b = a_brain("Skips twice", "It's in Deccan.", "It's in Deccan.", "It's in Deccan, Sir.")
    b.think("Where is FC Road?", on_text=said.append)
    check("twice: then it may answer, never silence", "".join(said).strip() == "It's in Deccan, Sir." and b.llm.sent[2][1].tool_config is None, said)
    # Groq: an error when a call was required and words came instead.
    class Refused(Exception): partial_text, code, status = "Kalyani Nagar", 400, "BAD_TOOL_CALL"
    for name, script, want in (("refused", (Refused(), ("where_is", {"place": "FC Road"}), "In Deccan."), "In Deccan."), ("refused twice", (Refused(), Refused(), "I can't tell."), "I can't tell.")):
        said = []; b = a_brain(name, *script, where_is="FC Road: Deccan Gymkhana, Pune.")
        b.think("Where is FC Road?", on_text=said.append)
        check(f"the lookup {name}: no talk of a lost connection", "".join(said).strip() == want, said)
    from skills import web
    saved = web._search
    web._search = lambda q, n=6, **k: "1. Trivia night at Social, 8 pm"
    try:
        check("a search says that what it doesn't say isn't known", "isn't known" in web.web_search("events") and web.web_search("x").startswith("1. Trivia"), web.web_search("events"))
        web._search = lambda q, n=6, **k: "Nothing found for 'x'."
        from core import panels
        web._search = lambda q, n=6, **k: "Trivia night\n8 pm at Social\nhttps://a.in/t\n\nComedy\n9 pm\nhttps://b.in/c"
        items = panels.from_text("web_search", {"query": "events"}, web.web_search("events"))[1]["items"]
        check("... and the panel shows the results alone", len(items) == 2 and "known" not in str(items), items)
        web._search = lambda q, n=6, **k: "Nothing found for 'x'."
        check("... nothing found stays as it is", web.web_search("x") == "Nothing found for 'x'.", web.web_search("x"))
    finally:
        web._search = saved
    m = [{"role": "user", "said": "a"}, {"role": "tool", "tool_name": "web_search", "content": "e" * 3000}, {"role": "tool", "tool_name": "list_files", "content": "f" * 3000}] + [{"role": "user", "said": "b"}] * 3
    brain.shorten_old_results(m)
    check("an old search keeps enough to answer from", 1000 <= len(m[1]["content"]) <= 1400 and len(m[2]["content"]) < 500, [len(x["content"]) for x in m[1:3]])


def routes_to_places():
    from skills import maps
    fake = {"statue of unity, india": [_hit("Statue of Unity", "tourism", "Garudeshwar Taluka, Narmada, Gujarat, India", 21.838, 73.719)],
            "lisbon, india": [_hit("Lisbon", "road", "Shastri Nagar, Delhi, India")], "german bakery, pune": BAKERIES,
            "fc road, pune": [_hit("Gopal Krushna Gokhale Path", "road", "Deccan Gymkhana, Pune, India", 18.5230, 73.8410)],
            "punawale, pune": [_hit("Punawale", "village", "Mulshi Subdistrict, Pune District, Maharashtra, India", 18.63, 73.74)]}
    saved = maps._nominatim, maps._place_search, maps.find_place, maps.near, maps.usual_places, maps._home_country
    _near = _near_home()
    maps._nominatim = lambda q, **kw: fake.get(q.lower(), [])
    maps._place_search = lambda n: []
    maps.find_place = lambda n: None
    maps.near, maps.usual_places, maps._home_country = (lambda: _near), (lambda: ["Pune", "Nagpur"]), (lambda: "India")
    try:
        hit, note = maps.resolve_place("Statue of Unity", True)
        check("a landmark is a place to go", hit and round(hit[0]) == 22 and not note, (hit, note))
        check("one word that's only a lane still isn't", maps.resolve_place("Lisbon", True)[0] is None)
        hit, note = maps.resolve_place("Lakeview Horizon, Punawale, Pune", True)
        check("a building the map doesn't have: its area, and said so", hit and abs(hit[0] - 18.63) < .01 and "Lakeview Horizon" in note and "Punawale" in note, (hit, note))
        check("... Google Maps still gets the building", maps.maps_name("Lakeview Horizon, Punawale, Pune", hit, note) == "Lakeview Horizon, Punawale, Pune", maps.maps_name("Lakeview Horizon, Punawale, Pune", hit, note))
        maps.find_place = lambda n: (18.50, 73.93, "Hadapsar, Pune") if n == "Hadapsar, Pune" else None
        hit, note = maps.resolve_place("Lakeside Tower, Hadapsar, Pune", True)
        check("an area not on the list is asked for, never the whole city", hit and hit[1] == 73.93 and "Lakeside Tower" in note, (hit, note))
        maps.find_place = lambda n: None
        hit, note = maps.resolve_place("Punawale Lakeview Riverside? Lakeview Horizon, Punahale", True)
        check("through the mishearings too", hit and abs(hit[0] - 18.63) < .01, (hit, note))
        hit, note = maps.resolve_place("Punahere?", True)
        check("and alone", hit is None or abs(hit[0] - 18.63) < .01, (hit, note))
        hit, note = maps.resolve_place("German Bakery, FC Road, Pune", True)
        check("the one nearest the road they named", hit and abs(hit[1] - 73.829) < .01 and "Erandwane" in note, (hit, note))
        hit, note = maps.resolve_place("Lonauvala Jarvis", True)
        check("JARVIS's own name isn't part of a place", hit and abs(hit[0] - 18.75) < .01, (hit, note))
        hit, note = maps.resolve_place("Zzyq Tower, Qqx", True)
        check("nothing at all: still asks", hit is None, (hit, note))
    finally:
        maps._nominatim, maps._place_search, maps.find_place, maps.near, maps.usual_places, maps._home_country = saved


def weather_in_words():
    from skills import web
    day = {"current": {"temperature_2m": 23.1, "apparent_temperature": 23.9, "relative_humidity_2m": 40, "weather_code": 0, "wind_speed_10m": 11.2},
           "daily": {"temperature_2m_max": [31.2], "temperature_2m_min": [19.4], "sunrise": ["2027-01-01T07:05"], "sunset": ["2027-01-01T18:10"]}}
    saved = web.requests.get, web._geocode
    asked = []
    web._geocode = lambda place: asked.append(place) or ([18.75, 73.4, "Lonavala, India"] if place == "Lonavala" else None)
    web.requests.get = lambda *a, **k: types.SimpleNamespace(json=lambda: day, raise_for_status=lambda: None)
    from skills import maps
    near, maps.near = maps.near, lambda: _near
    _near = _near_home()
    try:
        said = web.get_weather("Lonava")
        check("the day's high and low can't be taken for anything else", "now 23°C" in said and "high 31°C" in said and "low 19°C" in said and "–" not in said and "19.4" not in said, said)
        check("a misheard town: the closest around home, said openly", asked[-1] == "Lonavala" and "Lonava" in said.replace("Lonavala", ""), (asked, said))
        said = web.get_weather("Lonava Jarvis")
        check("without JARVIS's own name", asked[-1] == "Lonavala", asked)
    finally:
        web.requests.get, web._geocode, maps.near = saved[0], saved[1], near

    # Open-Meteo's own list has no Lonavala (1 Jan): the local one has, with where it is.
    near, maps.near = maps.near, lambda: _near
    get, places = web.requests.get, web._load_places
    web.requests.get, web._load_places = lambda *a, **k: types.SimpleNamespace(json=lambda: {"generationtime_ms": .1}, raise_for_status=lambda: None), dict
    try:
        hit = web._geocode("Lonavala")
        check("a town only the local list knows", hit and hit[:2] == [18.75, 73.40] and "Lonavala" in hit[2], hit)
        check("... and nothing for one nobody knows", web._geocode("Qqxville") is None)
    finally:
        web.requests.get, web._load_places, maps.near = get, places, near

    from datetime import datetime
    from core import greeting
    for raw in ("02-21", "1996-02-21", "02-21-1996", "21-02-1996", "21-02", "21/02/1996"):
        cfg = types.SimpleNamespace(get=lambda k, d=None: raw if k == "user.birthday" else d)
        check(f"birthday written as {raw}", greeting._is_birthday(cfg, datetime(2027, 2, 21, 12)) and not greeting._is_birthday(cfg, datetime(2027, 2, 2, 12)))
    cfg = types.SimpleNamespace(get=lambda k, d=None: "")
    check("no birthday given: none", not greeting._is_birthday(cfg, datetime(2027, 2, 21, 12)))


def first_words_sooner():
    from core.speech_stream import SentenceSplitter
    def cut(text, **kw):
        s = SentenceSplitter(50, keep_with=("Sir", "Boss", "ma'am"), **kw); out = []
        for i in range(0, len(text), 9): out += s.feed(text[i:i + 9])
        return out + s.flush()
    got = cut("Here’s the full route laid out on screen, Sir—distance, daily legs, fuel, food and overnight spots, plus an embedded map. Fine.")
    check("a long dash ends a first piece, 'Sir' stays with it", got[0].endswith("Sir") or got[0].endswith("Sir—"), got)
    got = cut("It’s about five hundred and forty kilometres—roughly sixteen hours on a bike, split over two days of riding. Fine.")
    check("without spaces around it too", got[0].startswith("It’s about") and "roughly" not in got[0], got)
    got = cut("Done, Sir—it's open.")
    check("a short reply stays whole", len(got) == 1, got)
    got = cut("The well-known state-of-the-art twenty-five year old reactor-grade material was tested in the laboratory today.")
    check("a hyphen isn't a dash", len(got) == 1 or got[0].endswith("today."), got)

    from core.live_voice import TwoLines
    class Line:
        is_open, connects = True, 1
        def __init__(self, name, wait): self.name, self.wait, self.asked = name, wait, 0
        def synthesize(self, *a):
            self.asked += 1; time.sleep(self.wait); return self.name.encode()
    slow, fast = Line("slow", .25), Line("fast", .02)
    lines = TwoLines(slow, fast, .05)
    check("the quicker line wins", lines.synthesize("a", "v") == b"fast")
    time.sleep(.3)
    lines.synthesize("b", "v")
    check("... and is asked first the next time", slow.asked == 1 and fast.asked == 2, (slow.asked, fast.asked))
    import yaml
    conf = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    check("the second line is asked sooner", 0.25 <= conf["voice"]["second_line_after_seconds"] <= 0.4, conf["voice"]["second_line_after_seconds"])


def the_right_title():
    from core import address

    for title, said, want in (
            ("Sir", "Understood, ma'am\u2014how can I assist you?", "Understood, Sir\u2014how can I assist you?"),
            ("Sir", "Sorry about that, ma\u2019am.", "Sorry about that, Sir."), ("Sir", "Of course, madam\u2014what now?", "Of course, Sir\u2014what now?"),
            ("Sir", "Hello Ma'am! How are you?", "Hello Sir! How are you?"), ("Sir", "Done. Ma'am, it's ready.", "Done. Sir, it's ready."),
            ("Sir", "\u0920\u0940\u0915 \u0939\u0948, \u092e\u0948\u092e\u0964", "\u0920\u0940\u0915 \u0939\u0948, \u0938\u0930\u0964"),
            ("Ma'am", "Right away, Sir.", "Right away, Ma'am."), ("Ma'am", "Yes sir, it is.", "Yes Ma'am, it is.")):
        check(f"to {title}: {said}", address.right_title(said, title) == want, address.right_title(said, title))
    for title, said in (("Sir", "I'll call Vaishnavi ma'am from now on, Sir."), ("Sir", "Madam Tussauds is in London."), ("Sir", "You say \"ma'am\" to a queen."),
                        ("Sir", "Dear Madam, I'm writing about the flat."), ("", "Right away, Sir."), ("Ma'am", "Sir Isaac Newton, in 1687."),
                        ("Ma'am", "It was Newton, Sir Isaac, who found it."), ("Sir", "Madam.")):
        check(f"left alone ({title or 'nobody known'}): {said}", address.right_title(said, title) == said, address.right_title(said, title))
    got, t = [], address.Titles("Sir", lambda text: got.append(text))
    for piece in ("Understood, m", "a'", "am", "\u2014how can I help? It's in the m", "ap, mad", "am.", "\n"):
        t.feed(piece)
    check("arriving in pieces too", "".join(got) == "Understood, Sir\u2014how can I help? It's in the map, Sir.\n", got)
    import random
    rng, wrong = random.Random(7), []
    talk = ("Sorry, ma'am. Madam Tussauds opens at nine, madam\u2014shall I book? Mam is a word, ma\u2019am; Priya is ma'am, and some maps mark it. "
            "Hi madam! M, s, Madam, good night, ma'am")
    for title in ("Sir", "Ma'am", "", "Boss"):
        for _ in range(300):
            out, left, f = [], talk, address.Titles(title, lambda text: out.append(text))
            while left:
                n = rng.randint(1, 9); f.feed(left[:n]); left = left[n:]
            f.flush()
            if "".join(out) != address.right_title(talk, title):
                wrong.append("".join(out))
    check("cut anywhere, always the same as whole", not wrong, wrong[:1])
    t = address.Titles("Sir", lambda text: got.append(text))
    got.clear(); t.feed("Good evening, Sir. The museum")
    check("...and only a word that may be one waits", "".join(got).startswith("Good evening, Sir. The"), got)

    b = a_brain("titles", "Sorry about that, ma'am.", "Yes, ma'am, it is.")
    got = []; b.think("Is audio checking on?", on_text=got.append)
    check("a whole reply to the owner", "".join(got).strip() == "Sorry about that, Sir.", got)
    check("...and it isn't kept the wrong way either", "ma'am" not in b.messages[-1]["text"], b.messages[-1])
    check("...nor without streaming", "ma'am" not in b.think("Is it still on?"))
    b = a_brain("her", "Of course, Sir.")
    b.cfg.speaking = address.Speaking("Priya", "Ma'am", True, "wife")
    got = []; b.think("Is audio checking on?", on_text=got.append)
    b.cfg.speaking = None
    check("...and to her", "".join(got).strip() == "Of course, Ma'am.", got)

    b = a_brain("told titles", "Right.")
    b.memory.save_person("Priya", "wife")
    b.registry.voice_checked, b.registry.knows_voice = (lambda: True), (lambda pid: True)
    for q in ("You are not saying ma'am to Priya.", "Again you didn't say ma'am.", "Can you say madam?", "Why did you call me madam?"):
        facts = b._who_is_who(q)
        check(f"told what each is called: {q}", 'Kunal' in facts and '"Sir"' in facts and "Priya" in facts and "\"Ma'am\"" in facts, facts)
    check("...not for a plain Sir", b._who_is_who("Yes sir, go on.") == "")


PARTS = [who_is_speaking, who_is_speaking_raw, told_who_is_who, memory_that_listens, its_own_voice, shut_down, nothing_asked, said_once, work_that_isnt, from_further_away,
         names_around_home, pages_of_its_own, closing_programs, where_things_are, routes_to_places, weather_in_words, first_words_sooner, the_right_title]

if __name__ == "__main__":
    only = {int(a) for a in sys.argv[1:] if a.isdigit()}
    for i, fn in enumerate(PARTS, 1):
        if not only or i in only:
            part(f"{i}. {fn.__name__.replace('_', ' ')}", fn)
    print(f"\n{'ALL PASSED' if not FAILED else f'{len(FAILED)} FAILED: ' + '; '.join(FAILED)}")
    sys.stdout.flush()
    os._exit(1 if FAILED else 0)
