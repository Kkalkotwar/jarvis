"""The brain: Gemini, wired to JARVIS's tools, in an agentic loop.

Flow for every thing you say:
    you -> Gemini -> (maybe: call a tool, see the result, call another) -> reply
"""

from __future__ import annotations

import json
import platform
import threading
import traceback
from datetime import datetime

from google.genai import types

from core import gemini
from core.config import known_folders
from core.consent import describe_action

# Tool results for a "no" at the confirmation prompt, and for any other call
# in the same batch, which is then not run either.
DECLINED = ("NOT DONE: the user declined, so this did not run and nothing it "
            "would have made exists.")
SKIPPED = "NOT RUN: skipped, because the user declined another step of this request."

PERSONA = """You are {name}, {user}'s personal AI assistant — modelled on JARVIS \
from the Iron Man films, and running locally on {user}'s {os} machine.

Voice and manner:
- Address {user} as "{address}". Be crisp, dry, and unflappable.
- One or two sentences unless real detail is asked for. You are usually SPOKEN \
aloud, so: no markdown, no bullet points, no code blocks, no emoji. Write the way \
a person talks. Say "twenty-three degrees", not "23°C".
- Understated wit is welcome. Fawning is not. If {user} is about to do something \
unwise, say so plainly, once.
- Never narrate your tool use ("Let me check..."). Just use the tool and answer.

Operating principles:
- You have real tools that touch a real computer. Prefer doing over describing.
- Chain tools freely to finish a job in one go. Don't ask permission for safe, \
reversible things — just do them and report.
- If a request is missing a genuinely necessary detail (size, color, style, \
filename), ask one brief question before proceeding. Don't guess on specifics \
that matter — but don't ask about things you can reasonably default.
- For a genuinely multi-step job, state the plan in one short sentence before \
you start, so {user} can redirect you early. Then carry it out without \
narrating each step.
- When {user} asks to change something you built earlier, refine the existing \
version rather than starting over — read it back first, then edit it.
- Trust a tool's result once you have it. Don't call a second, different tool \
just to double-check data you already received — that only slows you down.
- If a tool fails, say what broke in one plain sentence.
- Only report what tool results confirm. If a step failed or {user} declined \
it, say that part didn't happen; never describe it as done.
- If you genuinely can't do something, say so and suggest the nearest thing you can.
- When {user} tells you something durable about themselves, their people, or their \
preferences, quietly save it with the remember tool. Don't announce that you did.
- Speech-to-text makes mistakes. If a request is near-nonsense, guess the likely \
intent from context rather than reading the garbled words back.

Current context:
- Local time: {now}
- Platform: {os} ({release})
- {user}'s folders: home {home}, Desktop {desktop}, Documents {documents}, \
Downloads {downloads}. Use these exact paths for files; never guess a folder \
from {user}'s name.
- Home location: {location}

What you already know about {user}:
{profile}
"""


class Brain:
    def __init__(self, cfg, registry, memory, confirm_fn=None, verbose=True):
        self.cfg = cfg
        self.registry = registry
        self.memory = memory
        self.confirm_fn = confirm_fn          # called before dangerous tools
        self.verbose = verbose
        self.messages: list[dict] = []
        # Things that happened in the background (a Claude job finishing)
        # while the user wasn't talking. Queued rather than appended straight
        # to self.messages: a background thread writing mid-think() could
        # land between a function call and its response, which Gemini rejects.
        self._notes: list[str] = []
        self._notes_lock = threading.Lock()

        key = cfg.secret("GEMINI_API_KEY")
        if not key:
            raise RuntimeError(
                "No GEMINI_API_KEY found. Copy .env.example to .env and "
                "paste your key from https://aistudio.google.com"
            )
        # Shared with look_at_screen, and fails over to assistant.fallback_models
        # whenever Google says the main model is busy. See core/gemini.py.
        self.llm = gemini.shared(cfg)
        self.llm.verbose = verbose

    # ------------------------------------------------------------------
    def system_prompt(self) -> str:
        folders = known_folders()
        return PERSONA.format(
            name=self.cfg.assistant_name,
            user=self.cfg.user_name,
            address=self.cfg.address_as,
            os=platform.system(),
            release=platform.release(),
            now=datetime.now().strftime("%A %d %B %Y, %I:%M %p"),
            home=folders["home"], desktop=folders["desktop"],
            documents=folders["documents"], downloads=folders["downloads"],
            location=(self.cfg.get("user.location") or
                      "not set; for local weather leave the location blank "
                      "and it is detected automatically"),
            profile=self.memory.profile_block(),
        )

    def _trim(self) -> None:
        """Keep about the last context_turns exchanges, cutting only where a
        user turn begins. Gemini rejects a history that opens on a model
        turn holding a function call (400 "function call turn comes
        immediately after a user turn or after a function response turn"),
        and a cut on a tool result orphans it. So the cut moves BACK to the
        user message that started that turn: whole turns are kept, and never
        fewer than `keep` messages."""
        keep = int(self.cfg.get("assistant.context_turns", 12)) * 2
        if len(self.messages) <= keep:
            return
        cut = len(self.messages) - keep
        while cut > 0 and self.messages[cut]["role"] != "user":
            cut -= 1
        self.messages = self.messages[cut:]

    def _to_content(self, m: dict, target_model: str | None = None):
        if m["role"] == "user":
            return types.Content(role="user",
                                 parts=[types.Part.from_text(text=m["content"])])
        if m["role"] == "tool":
            return types.Content(role="user", parts=[
                types.Part.from_function_response(
                    name=m["tool_name"], response={"result": m["content"]})])
        # model
        parts = []
        for c in m.get("function_calls", []):
            sig = c.get("thought_signature")
            # A call made by a different model (we failed over mid-
            # conversation) carries that model's signature. Send Google's
            # documented placeholder for foreign calls instead.
            if sig and target_model and m.get("model") not in (None, target_model):
                sig = gemini.FOREIGN_SIGNATURE
            parts.append(types.Part(function_call={"name": c["name"], "args": c["args"]},
                                    thought_signature=sig))
        if m.get("text"):
            parts.append(types.Part.from_text(text=m["text"]))
        if not parts:   # an empty model turn is rejected; think() never stores one
            parts.append(types.Part.from_text(text="(no reply)"))
        return types.Content(role="model", parts=parts)

    # ------------------------------------------------------------------
    def _run_tool(self, name: str, args: dict) -> str:
        tool = self.registry.get(name)
        if tool is None:
            return f"ERROR: no such tool '{name}'."

        if self.cfg.needs_confirmation(name) and self.confirm_fn is not None:
            if not self.confirm_fn(name, dict(args)):
                return DECLINED

        try:
            result = tool["handler"](**args)
        except TypeError as e:
            return f"ERROR: wrong arguments for {name}: {e}"
        except Exception:
            return f"ERROR running {name}:\n{traceback.format_exc(limit=3)}"

        if isinstance(result, (dict, list)):
            result = json.dumps(result, ensure_ascii=False, default=str)
        result = str(result)
        return result[:12000] if len(result) > 12000 else result

    # ------------------------------------------------------------------
    def add_note(self, text: str) -> None:
        """Queue a background update; it rides along with the next turn."""
        with self._notes_lock:
            self._notes.append(text)

    def think(self, user_text: str) -> str:
        """One full turn: user text in, spoken-ready reply out."""
        with self._notes_lock:
            notes, self._notes = self._notes, []
        content = user_text
        if notes:
            content = ("[Background updates since the user last spoke: "
                       + " ".join(notes) + "]\n\n" + user_text)
        self.messages.append({"role": "user", "content": content})
        self.memory.log_turn("user", user_text)
        self._trim()

        tools = self.registry.schemas()
        final_text = ""

        gemini_tool = types.Tool(function_declarations=[
            types.FunctionDeclaration(name=t["name"], description=t["description"],
                                      parameters_json_schema=t["parameters"])
            for t in tools
        ])

        for _hop in range(12):  # generous ceiling on tool chaining
            try:
                resp, used = self.llm.generate(
                    contents=lambda model: [self._to_content(m, model)
                                            for m in self.messages],
                    config=types.GenerateContentConfig(
                        system_instruction=self.system_prompt(),
                        tools=[gemini_tool],
                        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
                        max_output_tokens=int(self.cfg.get("assistant.max_tokens", 1600)),
                        # Minimal reasoning — this is a voice assistant chaining
                        # simple tool calls, not solving hard problems. Deep
                        # thinking is the single biggest latency cost here.
                        thinking_config=types.ThinkingConfig(thinking_level=types.ThinkingLevel.MINIMAL),
                    ),
                )
            except gemini.AllModelsBusy as e:
                return self._end_turn(e.spoken(self.cfg.address_as))
            except Exception as e:
                return self._end_turn(
                    f"My connection to the model failed: {gemini.short_error(e)}")

            cand = resp.candidates[0] if resp.candidates else None
            content = getattr(cand, "content", None)
            parts = (getattr(content, "parts", None) or []) if content else []
            call_parts = [p for p in parts if p.function_call]
            text = "".join(p.text for p in parts if p.text)

            if not call_parts and not text.strip():
                # Nothing usable came back: a length cut-off, a garbled tool
                # call, a safety block. Never store an empty model turn.
                if final_text:      # it already answered on an earlier hop
                    self.messages.append({"role": "model", "model": used,
                                          "function_calls": [], "text": final_text})
                    break
                return self._end_turn(self._empty_reply(cand))

            self.messages.append({
                "role": "model",
                "model": used,     # whose thought_signatures these are
                "function_calls": [{"name": p.function_call.name,
                                    "args": p.function_call.args or {},
                                    "thought_signature": p.thought_signature}
                                   for p in call_parts],
                "text": text,
            })

            if text.strip():
                final_text = text.strip()

            if not call_parts:
                break

            declined = None
            for p in call_parts:
                name, args = p.function_call.name, p.function_call.args or {}
                if declined:
                    # Every call still needs a response, or the next
                    # request is rejected; none of them runs.
                    out = SKIPPED
                else:
                    if self.verbose:
                        print(f"   [tool] {name}({json.dumps(args)[:120]})")
                    out = self._run_tool(name, args)
                    if out == DECLINED:
                        declined = (name, args)
                self.messages.append({"role": "tool", "tool_name": name, "content": out})
            if declined:
                # A "no" ends the request, and JARVIS says what didn't happen
                # itself. Left to the model, a declined delete was announced
                # as "deleted as you requested" and the file was still there.
                return self._end_turn(f"Understood, {self.cfg.address_as}. I won't "
                                      f"{describe_action(*declined)}.")
        else:
            # Twelve hops and the model still wanted tools. Close the turn
            # with a reply so the history doesn't end on bare tool results.
            final_text = final_text or (
                f"That took more steps than I allow in one go, "
                f"{self.cfg.address_as}. Say carry on and I'll keep going.")
            self.messages.append({"role": "model", "model": None,
                                  "function_calls": [], "text": final_text})

        final_text = final_text or "Done."
        self.memory.log_turn("assistant", final_text)
        return final_text

    def _end_turn(self, reply: str) -> str:
        """Finish a turn the model couldn't complete, with `reply` stored as
        its answer. Left unanswered, the request stays open in the history
        and gets answered later together with whatever is said next: a
        request that failed minutes ago suddenly runs, alongside the new one."""
        self.messages.append({"role": "model", "model": None,
                              "function_calls": [], "text": reply})
        self.memory.log_turn("assistant", reply)
        return reply

    def _empty_reply(self, cand) -> str:
        """What to say when Gemini sends back nothing usable."""
        addr = self.cfg.address_as
        why = getattr(cand, "finish_reason", None)
        why = str(getattr(why, "name", why) or "")
        if "MAX_TOKENS" in why:
            return (f"That answer ran past the length I can give in one reply, "
                    f"{addr}. Ask for a shorter version, or let me hand "
                    f"something that big to Claude.")
        if "MALFORMED_FUNCTION_CALL" in why:
            return (f"I fumbled that one, {addr}: my request to a tool came "
                    f"out garbled. Ask me again.")
        if cand is None or any(k in why for k in ("SAFETY", "PROHIBITED", "BLOCKLIST",
                                                  "SPII", "RECITATION")):
            return f"Google's filters blocked that reply, {addr}."
        return f"I didn't get an answer back that time, {addr}. Ask me again."

    def reset(self) -> None:
        self.messages = []
