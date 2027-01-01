"""Which part of the brain on the screen lights up for what JARVIS really does
(Phase 14). Nothing here guesses: a part is lit because its tool runs, because
remembered facts went with the request, or because a build is under way.

`Lights` holds one request's work; `core/hud.py` tells it and sends `now()` to
the page (`ui/jarvis/brain.js`), which has a fixed circuit for each part."""
from __future__ import annotations

USED = 0.4          # how brightly a part still glows once its work is done

GROUPS = {"voice": "Voice", "memory": "Memory", "search": "Search", "weather": "Weather", "calendar": "Calendar",
          "mail": "Email", "files": "Files", "documents": "Documents", "maps": "Maps", "screens": "Screens",
          "data": "Data", "builds": "Building", "people": "People", "eyes": "Eyes", "laptop": "Laptop"}

# "core": worked out in the middle, by thinking alone. A new tool belongs here too
# (tests/test_living.py says so when one is missing).
TOOLS = {tool: group for group, tools in {
    "core": "solve_carefully calculate more_tools",
    "voice": "set_reply_language",
    "memory": "remember recall forget search_past_conversations standing_answers drop_checked_answer",
    "search": "web_search get_news read_webpage define_word search_papers open_url open_google guest_open",
    "weather": "get_weather",
    "calendar": "get_calendar_events create_calendar_event update_calendar_event delete_calendar_event show_my_day "
                "morning_briefing set_reminder list_reminders cancel_reminder",
    "mail": "get_emails read_email draft_email send_email add_task list_tasks complete_task",
    "files": "list_files find_files read_file write_file move_file delete_file drive_search drive_read drive_upload",
    "documents": "create_document add_to_document read_document fill_figure_slots remove_figure create_google_doc "
                 "add_to_google_doc create_google_slides",
    "maps": "plan_route where_is",
    "screens": "show_visual show_page build_ui list_visuals read_visual generate_image show_monitor",
    "data": "inspect_data chart_data quick_model create_google_sheet read_google_sheet add_rows_to_google_sheet",
    "builds": "delegate_to_claude refine_claude_job check_claude_jobs show_claude_job cancel_claude_job "
              "claude_edit_project claude_usage redirect_claude_job",
    "people": "remember_person forget_person remember_voice trust_person",
    "eyes": "look_at_screen take_screenshot",
    "laptop": "system_status current_time open_app close_app set_volume media_control lock_screen type_text "
              "run_python run_shell list_devices control_device run_scene",
}.items() for tool in tools.split()}


def group_of(tool: str) -> str:
    return TOOLS.get(tool, "core")


def behind(label: str) -> str:
    """The part a job in the background belongs to, from its label (core/background.py)."""
    first = label.split(" ")[0]
    return ("documents" if first in ("document", "figures") else "maps" if first == "stops"
            else "screens" if label.endswith(" display") else "core")


class Lights:
    """One request's work, in the order it happened. A dict update: never waits."""

    def __init__(self):
        self._at_work: list[str] = []       # tools running now
        self._used: dict[str, None] = {}    # parts used in this request, in order

    def turn(self) -> None:
        self._at_work, self._used = [], {}

    def tool(self, name: str) -> None:
        self._at_work = [*self._at_work, name]
        self.remembered(group_of(name))

    def done(self, name: str = "") -> None:
        """This tool has finished; without a name, whatever still runs."""
        left = list(self._at_work)
        if name in left:
            left.remove(name)
        self._at_work = left if name else []

    def remembered(self, group: str) -> None:
        """This part took part, without a tool: facts that went with the request."""
        if group != "core":
            self._used = {**self._used, group: None}

    def now(self, state: str, behind: str = "") -> dict:
        """{"state", "light": {part: 0..1}, "into"}: `into` is the part whose
        sparks run in to the core instead of out of it."""
        if state == "listening":
            return {"state": "listen", "light": {"voice": 1}, "into": "voice"}
        working = {group_of(t) for t in self._at_work} - {"core"}
        light = {g: 1 if g in working else USED for g in self._used} if state in ("thinking", "speaking") else {}
        if state == "speaking":
            light = {**light, "voice": USED} if working else {"voice": 1, **light}
        if behind and behind != "core":
            light.setdefault(behind, USED)
        name = "work" if working and state in ("thinking", "speaking") else {"thinking": "understand", "speaking": "speak"}.get(state, "rest")
        return {"state": name, "light": light, "into": ""}
