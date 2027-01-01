"""Recording the owner's voiceprint (python jarvis.py --enrol-voice), and
trying it out with anyone's voice (python jarvis.py --check-voice).

Enrolment takes about a minute: six lines read close to the laptop, three
repeated after JARVIS from across the room (so the voiceprint knows the far
voice too), then four short answers, which only go into the report: they
show how well a short answer is recognised on its own, which is how a yes
to a risky step is judged. Everything is recorded with the
same microphone path as voice mode (Ears.listen) and never leaves the
laptop; only the voiceprint (data/voiceprint.npz, a few vectors) is kept.
"""
from __future__ import annotations

import json

from core.speaker import NOT_YOU, UNSURE, YOU, VoiceID, download_model, speech_only

NEAR = [
    "Jarvis, what's on my calendar for tomorrow morning?",
    "Please open the brake caliper report and read me the summary.",
    "Remind me to call home at eight o'clock this evening.",
    "Delete the old drafts from my desktop folder, but keep the final one.",
    "How long would it take to ride to the hills on my motorbike?",
    "Send an email to the team saying the meeting moves to Thursday.",
]
FAR = [
    "Jarvis, turn the volume down a little.",
    "What's the weather going to be like this weekend?",
    "Yes, go ahead and run the script.",
]
SHORT = ["Yes.", "No.", "Stop.", "Yes, go ahead."]


def learn_name(listen, name: str, path, tell=print, times: int = 8) -> dict:
    """Say the name `times` times: what Whisper writes for it in this voice.
    A spelling JARVIS didn't take for its name, written twice or more, is kept
    in `path`. `listen()` returns the words heard."""
    from collections import Counter

    from core.attention import called, load_spellings, new_spelling

    known, said, understood, new = load_spellings(path), 0, 0, Counter()
    for i in range(times):
        tell(f"{i + 1} of {times}: say \"{name}\"" + (" from further away" if i >= times - 3 else ""))
        text = listen() or ""
        if not text:
            tell("(nothing heard)")
            continue
        said += 1
        if called(text, name, known) is not None:
            understood += 1
            tell(f"heard {text!r}: yes")
        else:
            word = new_spelling(text, name, known)
            new.update([word] if word else [])
            tell(f"heard {text!r}: not taken for my name yet")
    learned = sorted(w for w, n in new.items() if n >= 2)
    if learned:
        path.write_text(json.dumps(sorted(known | set(learned))), encoding="utf-8")
    return {"said": said, "understood": understood, "learned": learned}


def teach_name(cfg) -> None:
    """python jarvis.py --teach-name: about half a minute."""
    ears = _ears(cfg)
    name = cfg.assistant_name.capitalize()
    print(f"\n  I'll listen for my name the way you say it. Say \"{name}\" each time I ask.")
    try:
        r = learn_name(ears.listen, name, cfg.data_dir / "name_spellings.json",
                       tell=lambda t: print(f"      {t}"))
    except KeyboardInterrupt:
        return
    finally:
        ears.close()
    print(f"\n  I knew my name {r['understood']} times out of {r['said']}."
          + (f" I've also learned that you may sound like: {', '.join(r['learned'])}." if r["learned"] else "")
          + ("\n  Run this again somewhere quieter if that's low."
             if r["said"] and r["understood"] + 2 * len(r["learned"]) < r["said"] * 0.7 else "") + "\n")


def _speaker(cfg):
    """JARVIS's voice for the instructions, if it's working (else print only)."""
    try:
        from core.voice_out import Speaker

        speaker = Speaker(cfg)
        speaker.warm_up()
        return speaker
    except Exception as e:
        print(f"  (no voice for the instructions: {e})")
        return None


def _tell(speaker, text: str) -> None:
    print(f"\n  JARVIS: {text}")
    if speaker is not None:
        try:
            speaker.say(text)
        except Exception:
            pass


def _ears(cfg, speaker=None):
    from core.voice_in import Ears

    ears = Ears(cfg, speaker=speaker)
    print("  warming up the microphone...")
    ears.prepare()
    return ears


def _record(ears, prompt: str, min_seconds: float) -> object | None:
    """One utterance's audio, asked for once more if it was too short."""
    for attempt in range(2):
        print(f"\n      >>  {prompt}" if attempt == 0 else "      (once more, please)")
        print("      ● listening...")
        text = ears.listen()
        audio = ears.last_audio
        seconds = speech_only(audio)[1] if audio is not None else 0.0
        print(f"      heard: {text!r} ({seconds:.1f} s of speech)")
        if audio is not None and seconds >= min_seconds:
            return audio
    print("      skipped.")
    return None


def enrol(cfg) -> None:
    print("\n  ==== Your voiceprint (about a minute) ====")
    print("  JARVIS will learn your voice, so that only you can approve the risky")
    print("  steps it asks about first (deleting, sending email, running code).")
    print("  Your recordings stay on this laptop; only the voiceprint is kept.")
    ok, note = download_model(cfg)
    print(f"  {note}")
    if not ok:
        return
    speaker = _speaker(cfg)
    ears = _ears(cfg, speaker)
    voice = VoiceID(cfg)
    sentences, short = [], []
    try:
        _tell(speaker, "Part one. Sit as you usually do, close to the laptop, and read "
                       "each line aloud when it appears.")
        for line in NEAR:
            sentences.append(_record(ears, f"Read: {line}", 1.0))
        _tell(speaker, "Part two. Please move to the other side of the room, two or three "
                       "metres away. I'll say a line; repeat it after me, at your normal volume.")
        for line in FAR:
            _tell(speaker, f"Please repeat: {line}")
            sentences.append(_record(ears, f"Repeat: {line}", 1.0))
        _tell(speaker, "Part three. Back at the laptop, please. A few short answers.")
        for word in SHORT:
            short.append(_record(ears, f"Say: {word}", 0.2))
    except KeyboardInterrupt:
        print("\n  Stopped; nothing was saved.")
        return
    finally:
        ears.close()
        if speaker is not None:
            speaker.close()
    try:
        report = voice.enrol([s for s in sentences if s is not None],
                             [s for s in short if s is not None])
    except Exception as e:
        print(f"\n  Couldn't make the voiceprint: {e}. Please try again somewhere quieter.")
        return
    agree = report["agreement"]
    print(f"\n  Voiceprint saved ({report['sentences']} lines, {report['seconds']} s of speech).")
    print(f"  How alike your lines are, each against the rest: {min(agree):.2f} to {max(agree):.2f}"
          f" ({voice.accept:.2f} and up is clear)")
    if report["short"]:
        print("  Short answers against it: " + ", ".join(
            f"{w} {s:+.2f}" for w, s in zip([w for w, a in zip(SHORT, short) if a is not None],
                                            report["short"])))
        print(f"  (a yes approves on its own from {voice.approve:.2f} over "
              f"{voice.approve_seconds:.1f} s of speech: a lone \"Yes.\" is too short, so JARVIS "
              f"asks for \"yes, go ahead\")")
    low = [s for s in agree if s < voice.accept]
    if low:
        print(f"  {len(low)} line(s) scored under {voice.accept:.2f}: a noisy moment, perhaps. "
              f"Enrolling again somewhere quieter may help.")
    print("\n  From now on only your voice approves the steps JARVIS asks about first.")
    print("  Try it with someone else's voice too:  python jarvis.py --check-voice")
    print("  If it often asks your yes again, with a guest there:  python jarvis.py --enrol-yes\n")


YES = "Yes, go ahead."


def enrol_yes(cfg) -> None:
    """"Yes, go ahead." four times, then a guest three times (enrol_yes in
    core/speaker.py says when it's used). On its own, the rest is kept."""
    voice = VoiceID(cfg)
    if not voice.ready:
        print("\n  No voiceprint yet: python jarvis.py --enrol-voice first.\n")
        return
    speaker = _speaker(cfg)
    ears = _ears(cfg, speaker)
    try:
        _tell(speaker, "Say these three words four times, as you would to approve something.")
        mine = [_record(ears, f"You ({n} of 4): {YES}", voice.approve_seconds) for n in range(1, 5)]
        _tell(speaker, "Now someone else, please: the same words, three times. "
                       "If you're alone, just stay quiet.")
        guest = []
        for n in range(1, 4):
            clip = _record(ears, f"Your guest ({n} of 3): {YES}", voice.approve_seconds)
            if clip is None:
                break
            guest.append(clip)
    except KeyboardInterrupt:
        print("\n  Stopped; nothing was changed.")
        return
    finally:
        ears.close()
        if speaker is not None:
            speaker.close()
    try:
        r = voice.enrol_yes([a for a in mine if a is not None], guest)
    except Exception as e:
        print(f"\n  Couldn't use those: {e}.")
        return
    print(f"\n  Your takes against each other: {', '.join(f'{x:.2f}' for x in r['own'])}")
    if r["guest"]:
        print(f"  Your guest's against yours: {', '.join(f'{x:.2f}' for x in r['guest'])}")
    print("  JARVIS now knows your \"yes, go ahead\".\n" if r["used"] else
          f"  Not used: {r['why']}. Approvals work as before; "
          f"python jarvis.py --enrol-yes tries again.\n")


WORDS = {YOU: "you", NOT_YOU: "not you", UNSURE: "not sure"}


def check(cfg) -> None:
    """Anyone speaks; JARVIS says whose voice it thinks that was, with the
    score. Two silences in a row, or Ctrl-C, end it."""
    voice = VoiceID(cfg)
    if not voice.ready:
        print("\n  No voiceprint yet: python jarvis.py --enrol-voice\n")
        return
    ears = _ears(cfg)
    print(f"\n  Say anything, a few seconds at a time; anyone can try. The more is said, the "
          "surer it is. In a conversation it also goes by who spoke last. Ctrl-C to stop.")
    quiet = 0
    try:
        while quiet < 2:
            print("\n  ● listening...")
            text = ears.listen()
            if not text or ears.last_audio is None:
                quiet += 1
                continue
            quiet = 0
            v = voice.check(ears.last_audio)
            voice.log("check", v, text)
            print(f"  heard: {text}")
            print(f"  voice: {WORDS.get(v.who, v.who)} (score {v.score:+.2f}, "
                  f"{v.seconds:.1f} s of speech, {v.ms:.0f} ms)")
    except KeyboardInterrupt:
        pass
    finally:
        ears.close()
    print()
