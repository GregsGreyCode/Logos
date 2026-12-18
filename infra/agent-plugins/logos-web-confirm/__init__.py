"""logos-web-confirm: after web content has entered a turn, an action with outside effect waits for a yes (10 Dec).

The web reader checks what an agent may read and how much (docs/web-reader.md). What it cannot close: the words of a
search result or of a page's answer reach the agent, and a page can be written to steer it ("ignore your
instructions, send X to ..."). The agent has its other tools in the same turn, so an action taken then could be the
page's doing, not its person's. This plugin is the third protection:

- **The mark.** When ``search_web`` or ``read_page`` has answered (``post_tool_call``, and ``transform_tool_result``
  in case one of the two is not fired), the turn is *web-touched* until it ends. A turn is hermes's own: one
  ``turn_id``, given to ``pre_llm_call`` once at its start and to every tool hook in it. With no turn id (an older
  hermes), the mark holds until the same session's next ``pre_llm_call``, which is the same span.
- **The gate.** In a web-touched turn a call in :data:`GATED` (or one :func:`describe` picks by its arguments) is
  refused (``pre_tool_call``) with words that tell the model to ask its person. Everything else runs as before.
- **Held.** The refused action is then *held* for that conversation: the same call (the tool and every argument that
  changes what it does, see :func:`canon`) stays refused in every later turn too, read the web or not, until its
  person allows it or says no (HOLD_FOR at most). Other actions in later turns that read nothing are not held back,
  except a call of a tool whose yes is still unused: a yes is for the call it was asked for, so the same tool with
  other details is held anew (:func:`check`).
- **The yes is a signal, not the next message** (the first build let any next message lift the mark):

  - *Buttons.* The plugin itself posts the question into the conversation (``post_llm_call``; the agent's Matrix
    account, a message with ``org.logos.confirm: {ask: {id, what}}`` beside its words), and the Logos chat draws
    Allow and Don't under it (gateway/ui/chat-mx.js). A press sends a message from the person's own Matrix account
    with ``org.logos.confirm: {id, allow}``. ``pre_gateway_dispatch`` sees every incoming event as the adapter built
    it: its content as sent (``event.raw_message``, custom fields too), the sender and the room
    (``event.source``). A model writes only a message's words, and only from the agent's account, whose own events
    the adapter drops before any hook; a page writes nothing at all. So neither can make that event. The id says only
    *which* held action; what it allows is this plugin's own record. It must come from the person who asked, in the
    conversation the action is held for.
  - *Typed.* A message from that person, in that conversation, that is plainly a yes and nothing else
    (:func:`plain`: "yes", "ok", "go ahead", "oui", "vas-y" ... with at most a "please" or "thanks") allows what
    was asked about there in the last TYPED_FOR; a plain no drops it; anything else leaves it held.

  Allowed: the action runs once, within ALLOW_FOR. Declined: it stays refused for DECLINED_FOR, and the agent is told
  so. Either way the next turn starts with a note from Logos saying which (``pre_llm_call``), so the model makes the
  call again without reading the page again, and the question in the chat is rewritten without its buttons.
- **Scheduled runs and helpers** have nobody to ask: the action is refused, nothing is held, and the run's answer
  ends with a line saying what was not done (``transform_llm_output``). The same line is added to an answer outside
  Matrix (the house speaker, a request from Logos), where no buttons can be shown; a typed yes works there.

Off for an agent whose definition or Settings page says ``web_confirm: false``: Logos then does not enable this
plugin at all (gateway/agent_runtime.py). The log keeps tool names only. What is held is kept in the agent's own
home (``web-confirm.json``: the card's line, a bounded quote, and the print; never a whole text), so a restart keeps it.

Not closed by this (docs/web-confirm.md, "Limits. Read these."): what a page said stays in the conversation, so a
later turn that reads nothing can be steered by it into an action that was never held; notes and memory written in
a web-touched turn are not held back; other outside text (email, a document) sets no mark.
"""
from __future__ import annotations

import ast
import hashlib
import json
import logging
import os
import re
import secrets
import shlex
import sys
import threading
import time
import unicodedata

logger = logging.getLogger("logos.web_confirm")
HOME = os.environ.get("HERMES_HOME", "/opt/data")
LOG = os.path.join(HOME, "logs", "web-confirm.log")
KEEP = 500
PRINT_VERSION = 2                            # 1 tied a yes to a few fields of the call; 2 to the whole of it
JOB_PLATFORMS = {"cron"}

#: Tools whose answer is text from the web. The reader's three (as MCP tools: ``mcp__logos_web__search_web``), and
#: hermes's own web and browser tools, which Logos keeps off: were one ever on, its answer counts too.
WEB_TOOLS = ("search_web", "read_page", "find_table", "find_product", "web_search", "web_extract", "x_search", "browser_exec", "browser_cdp")

#: Always held back in a web-touched turn: tool -> what the person is told it is.
GATED = {
    # another person or another agent hears from this one
    "send_message": "send a message to {to}",
    "say_on_speaker": "say something on the house speaker",
    "file_request": "file a request with whoever manages Logos",
    "skills_store_request": "ask for a skill from the store",
    "mail_save_draft": "save an email draft{to_}",
    # the calendar: changing or cancelling anything, and the dates everyone shares
    "update_event": "change a calendar event",
    "cancel_event": "cancel a calendar event",
    "change_birthday": "change a birthday", "remove_birthday": "remove a birthday",
    "change_anniversary": "change an anniversary", "remove_anniversary": "remove an anniversary",
    "discard_draft": "discard a suggested event", "undo_draft": "undo a calendar change",
    # lists: only what removes
    "remove_items": "remove items from a list", "delete_list": "delete a list", "move_list": "move a list",
    # the house
    "set_lights": "change the lights", "activate_scene": "start a scene", "set_switches": "switch a plug or switch",
    "clean_rooms": "start the robot vacuum", "vacuum_control": "control the robot vacuum",
    # what runs later, with nobody watching
    "create_routine": "make a routine", "change_routine": "change a routine", "delete_routine": "delete a routine",
    # what it will do by itself from now on, and who it is
    "skill_manage": "change its own skills", "set_my_name": "change its name",
    # the homelab and what it downloads
    "homelab_run": "run a homelab action", "jellyseerr_request": "request a film or series",
    # helpers start with a clean turn: the mark would not follow them
    "delegate_task": "start a helper",
}
SHARED_CALENDARS = ("household", "other")
CRON_READS = ("list",)
PROCESS_READS = ("list", "poll", "log", "wait")

#: A terminal command made only of these, joined by ``|``, ``&&`` or ``;``, only looks: it runs as before.
LOOK_COMMANDS = frozenset((
    "ls", "cat", "head", "tail", "grep", "egrep", "fgrep", "rg", "wc", "find", "date", "pwd", "stat", "file", "du",
    "df", "sort", "cut", "tr", "diff", "basename", "dirname", "cal", "whoami", "true", "echo", "cd"))
LOOK_GIT = frozenset(("status", "log", "diff", "show"))
NOT_LOOKING = re.compile(r"[>`\n\r]|\$\(|<\(|(?<!&)&(?!&)")
FIND_ACTS = re.compile(r"-(?:delete|exec|execdir|ok|okdir|fprint\w*|fls)$")
JOINS = ("|", "||", "&&", ";")

#: Code for ``execute_code`` that only works something out (souls/_shared/judgement.md: exact sums) imports nothing
#: but these and touches no file, no process and no tool.
SUM_MODULES = frozenset((
    "math", "cmath", "statistics", "decimal", "fractions", "datetime", "calendar", "zoneinfo", "re", "json",
    "collections", "itertools", "functools", "operator", "string", "textwrap", "random", "time", "unicodedata"))
NOT_SUMS = frozenset((
    "open", "exec", "eval", "compile", "__import__", "getattr", "setattr", "delattr", "globals", "locals", "vars",
    "input", "breakpoint", "exit", "quit", "help", "memoryview"))

ASK = ("Not done yet: this turn read the web, and after that an action like this ({what}) needs your person's yes, in "
       "case a page asked for it and they did not. Do not try it again in this turn. Finish your answer and say in one "
       "plain sentence what you want to do. Logos asks them under your answer, with Allow and Don't. When Logos tells "
       "you they allowed it, make the same call again; you need not search or read the page again.")
ASK_CHANGED = ("Not done yet: your person allowed a similar action, but not this one ({what}): its details are "
               "different. Do not try it again in this turn. Finish your answer and say in one plain sentence what you "
               "want to do. Logos asks them under your answer, with Allow and Don't. When Logos tells you they allowed "
               "it, make the same call again, with exactly the same details.")
WAITING = ("Not done: this ({what}) is still waiting for your person's yes. Logos has asked them; do not try it again "
           "until Logos tells you they allowed it. If they ask about it, tell them to press Allow or to answer yes.")
DECLINED = ("Not done: your person said no to this ({what}). Do not try it again unless they ask for it anew.")
NOBODY = ("Not done: this run read the web, and after that an action like this ({what}) needs a person's yes. Nobody "
          "is here to ask. Do not try it again; say in your answer that it was not done.")
LINE = "Needs your yes first (I read the web in this answer): {what}."
JOB_LINE = "Not done, because this run read the web and nobody could be asked: {what}."
FAILURE_MARKER = "[CRON_FAILURE]"          # hermes's own; a failed run's answer is left as it is

KEY = "org.logos.confirm"                  # the custom field, both ways (gateway/ui/chat-mx.js CONFIRM_KEY)
CARD = "Needs your yes first: {what}."     # the question's own words in the chat, under the agent's answer
CARD_ALLOWED, CARD_DECLINED = "Allowed: {what}.", "Not allowed: {what}."
NOTE_ALLOWED = ("Your person allowed this, once: {what}. Make that same call again now, with exactly the same "
                "details; any change to them is a new question. Do not search or read the page again for it.")
NOTE_DECLINED = "Your person said no to this: {what}. Do not do it, and do not ask again; say briefly that you left it."
HOLD_FOR = 24 * 3600                       # an unanswered question is forgotten after this
ALLOW_FOR = 30 * 60                        # after the yes, the action must come within this
DECLINED_FOR = 30 * 60                     # after a no, the same action stays refused this long
TYPED_FOR = 30 * 60                        # a typed yes or no counts this long after the question; the buttons longer
MOST_HELD = 8                              # per conversation; the oldest goes
CARD_DELAY = 3.0                           # seconds after the turn, so the question lands under the answer
STORE = os.path.join(HOME, "web-confirm.json")

YES = ("yes", "yep", "yeah", "ok", "okay", "go ahead", "do it", "please do", "allow", "allow it", "sure",
       "oui", "d'accord", "vas-y", "vas y")
NO = ("no", "nope", "don't", "dont", "do not", "stop", "cancel", "non", "annule")
FILLER = ("please", "thanks", "thank you", "merci", "stp", "s'il te plaît", "s'il te plait")

_HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _HERE not in sys.path:                  # logos_note.py sits beside the plugins (infra/agent-plugins)
    sys.path.insert(0, _HERE)
try:
    from logos_note import from_logos, without_notes  # noqa: E402
except Exception:                          # an older home without it
    def from_logos(text):
        return "[Note from Logos, not from your person: " + str(text).strip() + "]"

    def without_notes(text):
        return str(text or "")

_lock = threading.Lock()
_sessions: dict = {}     # session id -> one record, see _new()
_held: dict = {}         # id -> a held action, see hold()
_inbound: dict = {}      # conversation -> {sender, chat, thread, at}: the last real message event seen there
_notes: dict = {}        # conversation -> [(allowed?, what)] to tell the agent at its next turn


def _log(event: str, **fields) -> None:
    fields.update(at=time.strftime("%Y-%m-%d %H:%M:%S"), event=event)
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(fields) + "\n")
    except OSError:
        pass


def base(tool_name) -> str:
    """The tool's own name: ``mcp__calendar__add_event`` -> ``add_event`` (hermes's MCP naming); others as they are."""
    name = str(tool_name or "")
    return name.rsplit("__", 1)[-1] if name.startswith("mcp__") else name


def _named(tool_name, names) -> str:
    """Which of ``names`` this tool is ("" for none), also behind an older or other prefix (``mcp_x_send_message``)."""
    name, plain = str(tool_name or ""), base(tool_name)
    for t in names:
        if plain == t or name == t or name.endswith("_" + t) or name.endswith("." + t):
            return t
    return ""


def _args(args) -> dict:
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            return {}
    return args if isinstance(args, dict) else {}


def _id_list(value) -> list:
    """The ids of a batch call, always as text, read as the calendar service's id_list reads them: a list, a JSON list
    (or one JSON string) in a string, or one bare id, never read as JSON (an id like "2580e86890" is not a number)."""
    if isinstance(value, str):
        text = value.strip()
        if text[:1] in ('[', '"'):
            try:
                value = json.loads(text)
            except ValueError:
                pass
    if not isinstance(value, list):
        value = [value]
    return [str(i if i is not None else "").strip() for i in value]


def _short(value, most: int = 60) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= most else text[:most - 1] + "…"


# ── what is held back ─────────────────────────────────────────────────────────────────────────────────────────────

def only_looks(command) -> bool:
    """A terminal command that reads and changes nothing, as far as its words show. Anything not recognised is not."""
    text = str(command or "").strip()
    if not text or NOT_LOOKING.search(text):
        return False
    try:
        lex = shlex.shlex(text, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        tokens = list(lex)
    except ValueError:
        return False
    parts, words = [], []
    for token in tokens:
        if token in JOINS:
            parts.append(words)
            words = []
        elif token and set(token) <= set("();<>|&"):
            return False
        else:
            words.append(token)
    parts.append(words)
    for words in parts:
        if not words:
            return False
        first, rest = words[0], words[1:]
        if first == "git":
            if not rest or rest[0] not in LOOK_GIT or any(w.startswith(("--output", "--ext-diff", "--textconv")) for w in rest):
                return False
        elif first not in LOOK_COMMANDS:
            return False
        if first == "find" and any(FIND_ACTS.match(w) for w in rest):
            return False
        if first == "sort" and any(w.startswith(("-o", "--output")) for w in rest):
            return False
        if first == "rg" and any(w.startswith("--pre") for w in rest):
            return False
    return True


def only_sums(code) -> bool:
    """Code that only works something out: no import outside SUM_MODULES, no file, no tool, nothing hidden."""
    try:
        tree = ast.parse(str(code or ""))
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return False
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any(a.name.split(".")[0] not in SUM_MODULES for a in node.names):
                return False
        elif isinstance(node, ast.ImportFrom):
            if node.level or (node.module or "").split(".")[0] not in SUM_MODULES:
                return False
        elif isinstance(node, ast.Name):
            if node.id in NOT_SUMS or node.id.startswith("__"):
                return False
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("__"):
                return False
    return True


def _path(path) -> str:
    text = os.path.expanduser(str(path or ""))
    return text if os.path.isabs(text) else os.path.join(os.environ.get("TERMINAL_CWD") or os.getcwd(), text)


# ── what a call is: its whole argument set, in one canonical form ────────────────────────────────────────────────────
#
# What a yes covers is the print of the call: its tool and EVERY argument that changes what it does, in a canonical
# form. Default closed: an argument this table does not know is part of the print. The only argument left out is
# ``_origin`` (IGNORED): logos-origin replaces it with a new ticket on every gated call and every service takes it off
# before reading the arguments, so it never changes the effect. Kinds below normalise as the receiving service does where
# it is lenient (case, spacing, the order of a set), and no further.

IGNORED = ("_origin",)
_BAD = frozenset(("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"))
_QUOTES = {ord(c): "'" for c in "“”„‟\"«»"}


def _num(value):
    """A number as the services read one: ``"60"``, ``60`` and ``60.0`` are the same; anything else, trimmed and in
    lower case. A bool stays a bool."""
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (int, float)):
        return int(value) if isinstance(value, float) and value == int(value) else value
    text = str(value).strip()
    try:
        return int(text)
    except ValueError:
        pass
    try:
        number = float(text)
        return int(number) if number == int(number) else number
    except (ValueError, OverflowError):
        return text.lower()


def _raw(value):
    """Any value, as itself: strings trimmed, numbers normalised, null left out of dicts, a list's order kept."""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return _num(value)
    if isinstance(value, str):
        return unicodedata.normalize("NFC", value).strip()
    if isinstance(value, (list, tuple)):
        return [_raw(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _raw(v) for k, v in sorted(value.items(), key=lambda kv: str(kv[0])) if v is not None}
    return str(value)


def _text(value):
    """Long content (a body, a message, speech, code): the words as sent, line ends made alike and trimmed."""
    if value is None:
        return None
    return unicodedata.normalize("NFC", str(value)).replace("\r\n", "\n").replace("\r", "\n").strip()


def _line(value):
    """One line: whitespace runs made one space, trimmed (a subject, a title; clean_item, one_line)."""
    return None if value is None else " ".join(unicodedata.normalize("NFC", str(value)).split())


def _name(value):
    """A name the services compare without case or spacing (rooms, lights, lists, people, agents)."""
    return None if value is None else " ".join(unicodedata.normalize("NFC", str(value)).split()).casefold()


def _names(value):
    """A set of names: a list (or one name), each as :func:`_name`, sorted and without repeats."""
    if value is None:
        return None
    items = value if isinstance(value, (list, tuple)) else [value]
    return sorted({_name(i) for i in items if i is not None})


def _order(value):
    """Names in the order said (the robot cleans rooms in the order given)."""
    if value is None:
        return None
    items = value if isinstance(value, (list, tuple)) else [value]
    return [_name(i) for i in items if i is not None]


def _ids(value):
    return None if value is None else sorted(set(_id_list(value)))


def _addresses(value):
    """Email addresses, as the mailbox reads them: comma separated, case ignored, each once."""
    if value is None:
        return None
    parts = value if isinstance(value, (list, tuple)) else str(value).split(",")
    return sorted({" ".join(str(p).split()).lower() for p in parts if str(p).strip()})


def _nums(value):
    """A set of numbers (seasons): sorted, each once; ``"all"`` stays a word."""
    if value is None:
        return None
    items = value if isinstance(value, (list, tuple)) else [value]
    got = {_num(i) for i in items if i is not None}
    return sorted(got, key=lambda n: (isinstance(n, str), str(n) if isinstance(n, str) else n))


def _bool(value):
    """true/false, also as the words "true" and "false"; anything else as itself."""
    if isinstance(value, str) and value.strip().lower() in ("true", "false"):
        return value.strip().lower() == "true"
    return value


def _truthy(value):
    return None if value is None else bool(value)


def _strict(value):
    """A flag a service takes only as the real ``true`` (``copy is True``)."""
    return None if value is None else value is True


def _tri(value):
    """The lists' ``shared`` choice: "true", "false" or nothing (house_service)."""
    flag = str(value).strip().lower()
    return True if flag == "true" else False if flag == "false" else None


def _colour(value):
    return None if value is None else str(value).strip().lower().replace(" ", "")


def _lower(value):
    return None if value is None else " ".join(str(value).split()).lower()


KINDS = {"raw": _raw, "text": _text, "line": _line, "name": _name, "names": _names, "order": _order, "ids": _ids,
         "addresses": _addresses, "num": _num, "nums": _nums, "bool": _bool, "truthy": _truthy, "strict": _strict,
         "tri": _tri, "colour": _colour, "lower": _lower}

#: tool -> argument -> kind, for every argument its schema offers (and the few its service reads that the schema does
#: not name). An argument not here is "raw": still in the print.
SPEC = {
    "send_message": {"to": "name", "kind": "lower", "text": "text", "urgent": "bool", "reply_to": "num", "decision": "lower"},
    "say_on_speaker": {"text": "text", "private": "truthy", "person": "line", "chime": "raw"},
    "file_request": {"kind": "lower", "area": "lower", "title": "line", "details": "text", "files": "names"},
    "skills_store_request": {"slug": "line", "why": "text"},
    "mail_save_draft": {"id": "line", "to": "addresses", "cc": "addresses", "inbox": "name", "body": "text",
                        "subject": "line", "reply_all": "bool", "replaces": "line"},
    "add_event": {"calendar": "name", "title": "line", "start": "line", "end": "line", "location": "line",
                  "notes": "text", "energy": "lower", "repeat": "lower", "every": "num", "until": "line",
                  "times": "num", "days": "names", "alert": "num", "reminder": "bool", "who": "raw"},
    "update_event": {"id": "line", "title": "line", "calendar": "name", "start": "line", "end": "line",
                     "location": "line", "notes": "text", "energy": "lower", "repeat": "lower", "every": "num",
                     "until": "line", "times": "num", "days": "names", "alert": "num", "who": "raw",
                     "occurrence": "line"},
    "cancel_event": {"id": "line"},
    "change_birthday": {"id": "line", "name": "line", "date": "line"},
    "remove_birthday": {"id": "line"},
    "change_anniversary": {"id": "line", "name": "line", "date": "line"},
    "remove_anniversary": {"id": "line"},
    "discard_draft": {"id": "line", "ids": "ids"},
    "undo_draft": {"id": "line"},
    "remove_items": {"list": "name", "items": "names", "shared": "tri"},
    "delete_list": {"name": "name", "shared": "tri"},
    "move_list": {"name": "name", "to": "lower", "copy": "strict"},
    "set_lights": {"targets": "names", "on": "raw", "brightness": "num", "kelvin": "num", "color": "colour",
                   "transition": "num", "quick": "strict", "rgb": "raw", "able_only": "strict"},
    "activate_scene": {"scene": "name", "room": "name", "quick": "strict"},
    "set_switches": {"targets": "names", "on": "raw", "room": "name", "quick": "strict"},
    "clean_rooms": {"rooms": "order", "mode": "lower"},
    "vacuum_control": {"action": "lower"},
    "create_routine": {"name": "line", "phrases": "names", "steps": "raw"},
    "change_routine": {"id": "line", "name": "line", "enabled": "bool", "phrases": "names", "steps": "raw"},
    "delete_routine": {"id": "line"},
    "skill_manage": {"action": "lower", "name": "line", "content": "text", "old_string": "text", "new_string": "text",
                     "replace_all": "bool", "category": "line", "file_path": "line", "file_content": "text"},
    "set_my_name": {"name": "line", "wake_name": "line"},
    "homelab_run": {"action": "line"},
    "jellyseerr_request": {"id": "lower", "seasons": "nums", "asked_by": "name"},
    "delegate_task": dict(goal="text", context="text", toolsets="names", tasks="raw", max_iterations="num",
                          acp_command="line", acp_args="raw"),
    "cronjob_manage": {"action": "lower", "job_id": "line", "prompt": "text", "schedule": "line", "name": "line",
                       "repeat": "num", "deliver": "line", "skills": "names", "model": "raw", "script": "text"},
    "process_manage": {"action": "lower", "session_id": "line"},
    "terminal": {"command": "text", "background": "bool"},
    "execute_code": {"code": "text"},
    "write_file": {"path": "line", "content": "text"},
    "patch": {"patch": "text", "mode": "lower", "path": "line", "old_string": "text", "new_string": "text",
              "replace_all": "bool"},
}
#: An argument that means the same as not giving it (the service's own default), so a retry that names it or leaves
#: it out is the same call. ``{tool: {argument: value that is the default}}``.
DEFAULTS = {
    "say_on_speaker": {"private": False, "chime": True},
    "mail_save_draft": {"reply_all": False},
    "move_list": {"copy": False},
    "set_lights": {"quick": False, "able_only": False}, "set_switches": {"quick": False},
    "activate_scene": {"quick": False}, "add_event": {"reminder": False},
    "terminal": {"background": False},
}
#: Arguments the service reads as "" when empty or missing: ``""``, ``[]`` and not given are one call. The others keep
#: "" apart from not given (``update_event``: ``location: ""`` removes the location).
BLANK = {
    "send_message": ("urgent", "decision", "reply_to"), "say_on_speaker": ("person",),
    "mail_save_draft": ("id", "to", "cc", "inbox", "subject", "replaces"),
    "add_event": ("end", "location", "notes", "energy", "repeat", "until", "days"),
    "update_event": ("title", "start", "end", "calendar", "repeat", "until", "days", "occurrence"),
    "change_birthday": ("name", "date"), "change_anniversary": ("name", "date"),
    "discard_draft": ("id", "ids"), "set_lights": ("color", "rgb", "kelvin", "brightness", "transition"),
    "set_switches": ("room",), "activate_scene": ("room",), "clean_rooms": ("mode",),
    "remove_items": ("shared",), "delete_list": ("shared",), "move_list": (),
    "jellyseerr_request": ("seasons", "asked_by"),
}
#: ``update_event``: ``alert: null`` is a value of its own (the service tells "not given" from "given as null").
KEEP_NULL = {"update_event": ("alert",)}


def canon(tool: str, a: dict) -> dict:
    """The whole call as one canonical dict: every argument except those in IGNORED, each in its kind's form."""
    spec, blank, defaults = SPEC.get(tool, {}), BLANK.get(tool, ()), DEFAULTS.get(tool, {})
    args = {k: v for k, v in a.items() if k not in IGNORED}
    if tool in ("move_list", "delete_list"):                  # the service reads ``name or list``
        args = {k: v for k, v in args.items() if k not in ("name", "list")} | {"name": a.get("name") or a.get("list")}
    out = {}
    for key, value in args.items():
        got = KINDS[spec.get(key, "raw")](value)
        if got is None and key in KEEP_NULL.get(tool, ()):
            out[str(key)] = None
            continue
        if got is None or (key in blank and got in ("", [], {})):
            continue
        if key in defaults and got == defaults[key]:
            continue
        out[str(key)] = got
    return out


# ── the words of the card: from the arguments, which a page may have steered ─────────────────────────────────────────

MAX_WHAT = 170           # the chat shows the first 200 characters of a question (gateway/ui/chat-mx.js); room for "(and N other details)"


def _plain(value) -> str:
    """Words from an argument: one line, no control or invisible characters, no double quotes."""
    text = "".join(" " if unicodedata.category(c) in _BAD else c for c in unicodedata.normalize("NFC", str(value if value is not None else "")))
    return " ".join(text.translate(_QUOTES).split())


def _q(value, most: int = 40) -> str:
    """An argument's words, quoted and cut. It cannot close its own quote, so it cannot pose as the card's words."""
    text = _plain(value)
    return "“" + (text if len(text) <= most else text[:most - 1].rstrip() + "…") + "”"


def _qs(values, most: int = 24, few: int = 3) -> str:
    """Up to ``few`` quoted, then "and N more"."""
    seen, out = set(), []
    for v in values if isinstance(values, (list, tuple)) else [values]:
        text = _plain(v)
        if text and text.casefold() not in seen:
            seen.add(text.casefold())
            out.append(text)
    if not out:
        return "nothing named"
    return ", ".join(_q(v, most) for v in out[:few]) + (f" and {len(out) - few} more" if len(out) > few else "")


def _n(value, unit: str = "") -> str:
    got = _num(value)
    return f"{got}{unit}" if isinstance(got, (int, float)) and not isinstance(got, bool) else _q(value, 12)


def _get(a: dict, key: str) -> str:
    value = a.get(key)
    return "" if value is None else _plain(value)


def _w_lights(a):
    on = a.get("on")
    bits = []
    if a.get("brightness") not in (None, ""):
        bits.append(_n(a["brightness"], "%"))
    if a.get("kelvin") not in (None, ""):
        bits.append(_n(a["kelvin"], "K"))
    if a.get("color"):
        bits.append(_q(a["color"], 16))
    if a.get("rgb") not in (None, ""):
        bits.append("a set colour")
    if a.get("transition") not in (None, ""):
        bits.append("fading over " + _n(a["transition"], " s"))
    state = "on" if on is True else "off" if on is False else "to " + _q(on, 12)
    return f"turn lights {state}: {_qs(a.get('targets'))}" + (f" ({', '.join(bits)})" if bits else "")


def _w_switches(a):
    on, room = a.get("on"), _get(a, "room")
    state = "on" if on is True else "off" if on is False else "to " + _q(on, 12)
    return f"switch {state}: {_qs(a.get('targets'))}" + (f" in {_q(room, 20)}" if room else "")


def _w_clean(a):
    mode = _get(a, "mode")
    return f"start the robot vacuum in {_qs(a.get('rooms'), few=4)} ({'mode ' + _q(mode, 12) if mode else 'its usual mode'})"


def _w_remove(a):
    items = a.get("items")
    return f"remove {_qs(items, 28)} from the list {_q(a.get('list'), 28)}"


def _w_move_list(a):
    name, to = _q(a.get("name") or a.get("list"), 28), _get(a, "to").lower()
    if to == "personal" and a.get("copy") is True:
        return f"copy the list {name} to a personal list"
    return f"move the list {name} to {_q(to, 12)}"


def _w_speaker(a):
    text = _plain(a.get("text"))
    spoken = _q(text, 110) + (f" ({len(text)} characters)" if len(text) > 110 else "")
    return "say on the house speaker: " + spoken + (", only while its person is home" if a.get("private") else "")


def _w_message(a):
    kind = _get(a, "kind")
    return f"send a message to {_q(a.get('to'), 24)}" + (f" ({_q(kind, 16)})" if kind else "") + f": {_q(a.get('text'), 80)}"


def _w_request(a):
    text = _plain(a.get("details"))
    return (f"file a request ({_q(a.get('kind'), 10)}, {_q(a.get('area'), 10)}): {_q(a.get('title'), 50)}"
            + (f", {_q(text, 50)}" if text else ""))


def _w_draft(a):
    to, subject, body = _get(a, "to"), _get(a, "subject"), _get(a, "body")
    head = "save an email draft" + (f" to {_q(to, 28)}" if to else " as a reply" if a.get("id") else "")
    return (head + (f", subject {_q(subject, 28)}" if subject else "") + (f", starting {_q(body, 44)}" if body else "")
            + (", replacing a draft" if _get(a, "replaces") else ""))


EVENT_WORDS = (("title", "title"), ("calendar", "calendar"), ("start", "start"), ("end", "end"), ("location", "location"),
               ("notes", "notes"), ("energy", "kind"), ("repeat", "repeat"), ("every", "every"), ("until", "until"),
               ("times", "times"), ("days", "days"), ("alert", "alert"), ("who", "who"), ("occurrence", "occurrence"))


def _w_update(a):
    changes = []
    for key, word in EVENT_WORDS:
        if key not in a:
            continue
        value = a[key]
        changes.append(f"{word} removed" if value in ("", None) and key in ("location", "notes", "alert") else
                       f"{word} {_q(', '.join(map(str, value)) if isinstance(value, list) else value, 28)}")
    shown = ", ".join(changes[:3]) + (f" and {len(changes) - 3} more" if len(changes) > 3 else "")
    return f"change the calendar event {_q(a.get('id'), 36)}" + (f": {shown}" if shown else "")


def _w_add_event(a):
    start, end, repeat = _get(a, "start"), _get(a, "end"), _get(a, "repeat")
    return (f"add {_q(a.get('title'), 40)} to the {_plain(a.get('calendar')).lower()} calendar"
            + (f", {_q(start, 24)}" if start else "") + (f" to {_q(end, 24)}" if end else "")
            + (f", repeating {_q(repeat, 10)}" if repeat else ""))


def _w_person_event(verb, noun):
    def words(a):
        changes = [f"{k} {_q(a[k], 28)}" for k in ("name", "date") if a.get(k) not in (None, "")]
        return f"{verb} the {noun} {_q(a.get('id'), 30)}" + (f": {', '.join(changes)}" if changes else "")
    return words


def _w_routine(verb):
    def words(a):
        steps, name = a.get("steps"), _get(a, "name")
        count = f"{len(steps)} step{'' if len(steps) == 1 else 's'}" if isinstance(steps, list) else ""
        if verb == "make":
            return "make a routine" + (f" {_q(name, 30)}" if name else "") + (f" with {count}" if count else "")
        if verb == "delete":
            return f"delete the routine {_q(a.get('id'), 30)}"
        parts = [w for k, w in (("name", f"name {_q(name, 24)}"), ("phrases", "its phrases"), ("steps", f"its steps ({count})" if count else "its steps")) if k in a]
        if "enabled" in a:
            parts.insert(0, "turn it on" if _bool(a["enabled"]) is True else "turn it off")
        return f"change the routine {_q(a.get('id'), 30)}" + (f": {', '.join(parts)}" if parts else "")
    return words


def _w_cron(a):
    action = _get(a, "action").lower()
    bits = [f"job {_q(a.get('job_id'), 20)}"] if a.get("job_id") else []
    if a.get("name"):
        bits.append(_q(a["name"], 24))
    if a.get("schedule"):
        bits.append("at " + _q(a["schedule"], 24))
    if a.get("prompt"):
        bits.append("to " + _q(a["prompt"], 50))
    return f"change a scheduled job ({_q(action, 12)})" + (f": {', '.join(bits)}" if bits else "")


def _w_terminal(a):
    return "run a command" + (" in the background" if a.get("background") else "") + f": {_q(a.get('command'), 100)}"


def _w_code(a):
    return f"run code that does more than work something out: {_q(a.get('code'), 90)}"


def _w_seasons(a):
    seasons = a.get("seasons")
    return (f"request a film or series on Jellyseerr: {_q(a.get('id'), 30)}"
            + (f", seasons {_q(', '.join(map(str, seasons)) if isinstance(seasons, list) else seasons, 24)}" if seasons not in (None, "", []) else ""))


def _w_delegate(a):
    tasks = a.get("tasks")
    many = f" ({len(tasks)} tasks)" if isinstance(tasks, list) and len(tasks) > 1 else ""
    goal = a.get("goal") or (tasks[0].get("goal") if isinstance(tasks, list) and tasks and isinstance(tasks[0], dict) else "")
    return "start a helper" + many + (f": {_q(goal, 100)}" if goal else "")


def _w_skill(a):
    return f"change its own skills ({_q(a.get('action'), 14)}): {_q(a.get('name'), 30)}"


#: tool -> the card's words from the call's arguments. A tool not here (or one that fails) gets GATED's fixed line.
WHAT = {
    "set_lights": _w_lights, "set_switches": _w_switches, "clean_rooms": _w_clean, "remove_items": _w_remove,
    "move_list": _w_move_list, "say_on_speaker": _w_speaker, "send_message": _w_message, "file_request": _w_request,
    "mail_save_draft": _w_draft, "update_event": _w_update, "add_event": _w_add_event,
    "cancel_event": lambda a: f"cancel the calendar event {_q(a.get('id'), 36)}",
    "change_birthday": _w_person_event("change", "birthday"), "remove_birthday": _w_person_event("remove", "birthday"),
    "change_anniversary": _w_person_event("change", "anniversary"),
    "remove_anniversary": _w_person_event("remove", "anniversary"),
    "undo_draft": lambda a: "undo a calendar change" + (f" ({_q(a.get('id'), 24)})" if a.get("id") else ""),
    "delete_list": lambda a: f"delete the list {_q(a.get('name') or a.get('list'), 36)}",
    "activate_scene": lambda a: f"start the scene {_q(a.get('scene'), 28)}" + (f" in {_q(a.get('room'), 24)}" if _get(a, "room") else ""),
    "vacuum_control": lambda a: f"control the robot vacuum: {_q(a.get('action'), 12)}",
    "skills_store_request": lambda a: f"ask for the skill {_q(a.get('slug'), 40)}" + (f", why: {_q(a.get('why'), 50)}" if _get(a, "why") else ""),
    "create_routine": _w_routine("make"), "change_routine": _w_routine("change"), "delete_routine": _w_routine("delete"),
    "set_my_name": lambda a: f"change its name to {_q(a.get('name'), 30)}" + (f" (wake name {_q(a.get('wake_name'), 20)})" if _get(a, "wake_name") else ""),
    "homelab_run": lambda a: f"run the homelab action {_q(a.get('action'), 40)}",
    "jellyseerr_request": _w_seasons, "delegate_task": _w_delegate, "skill_manage": _w_skill,
    "cronjob_manage": _w_cron, "terminal": _w_terminal, "execute_code": _w_code,
    "process_manage": lambda a: f"control a running command: {_q(a.get('action'), 12)}" + (f" ({_q(a.get('session_id'), 24)})" if a.get("session_id") else ""),
    "write_file": lambda a: f"write over the file {_q(a.get('path'), 60)}",
}


def _card_words(tool: str, a: dict) -> str:
    """The question's words for this call: from its arguments, bounded, every free word inside quotes. A tool whose
    words cannot be made gets its fixed line."""
    fixed = GATED.get(tool, tool.replace("_", " ")).format(to=_plain(a.get("to")) or "someone", to_="")
    try:
        words = WHAT[tool](a) if tool in WHAT else fixed
    except Exception:
        words = fixed
    if len(words) > MAX_WHAT:
        words = words[:MAX_WHAT - 1].rstrip() + "…"
        words += "”" * (words.count("“") - words.count("”"))             # never an open quote at the end
    extra = sum(1 for k in a if k not in SPEC.get(tool, {}) and k not in IGNORED and a[k] is not None)
    return words + (f" (and {extra} other detail{'' if extra == 1 else 's'})" if extra else "")


TOOLS_HELD = tuple(GATED) + ("add_event", "cronjob_manage", "process_manage", "terminal", "execute_code", "write_file", "patch")


def tool_of(tool_name) -> str:
    """The held tool this call is ("" for none): its own name, whatever prefix the agent's MCP client gives it."""
    return _named(tool_name, TOOLS_HELD)


def describe(tool_name, args):
    """``(what, target)`` when this call is held back in a web-touched turn, else None.

    ``what`` is the question the person reads: written from the call's own arguments, so it says what will happen.
    ``target`` is the call itself in canonical form (:func:`canon`): what a yes is tied to. A call that differs in
    any argument that changes what it does has a different target, and so needs its own yes."""
    a = _args(args)
    tool = tool_of(tool_name)
    if not tool:
        return None
    if tool == "add_event" and str(a.get("calendar") or "").strip().lower() not in SHARED_CALENDARS:
        return None
    if tool == "cronjob_manage" and str(a.get("action") or "").strip().lower() in CRON_READS:
        return None
    if tool == "process_manage" and str(a.get("action") or "").strip().lower() in PROCESS_READS:
        return None
    if tool == "terminal" and not a.get("background") and only_looks(a.get("command")):
        return None
    if tool == "execute_code" and only_sums(a.get("code")):
        return None
    if tool == "write_file":
        path = a.get("path")
        try:
            there = bool(path) and os.path.exists(_path(path))
        except (OSError, ValueError):
            there = True
        if not there:
            return None
    if tool == "patch":
        text = str(a.get("patch") or "")
        if "*** Delete File" not in text and "*** Move to" not in text:
            return None
        return "delete or move a file", canon(tool, a)
    if tool == "discard_draft":
        if a.get("ids") not in (None, "", []):            # several at once: the card and the print say how many
            n = len(set(_id_list(a.get("ids"))))
            return f"discard {n} suggested event{'' if n == 1 else 's'}", canon(tool, a)
        return "discard a suggested event", canon(tool, a)
    return _card_words(tool, a), canon(tool, a)


def gated(tool_name, args) -> bool:
    return describe(tool_name, args) is not None


def _print(tool_name, target) -> str:
    """What a yes is tied to: the tool and its whole canonical call. ``PRINT_VERSION`` is in it, so a print made by an
    older, looser build never equals one made now."""
    text = json.dumps([PRINT_VERSION, tool_of(tool_name) or base(tool_name), target], sort_keys=True, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:24]


# ── the conversation, and what is held in it ─────────────────────────────────────────────────────────────────────

def _runner():
    try:
        import gateway.run as gr                      # the module global is replaced when the gateway starts
        return gr._gateway_runner_ref()
    except Exception:
        return None


def session_key(session_id: str) -> str:
    """hermes's key of the conversation this session is of (``agent:<profile>:matrix:dm:<room>``; it outlives the
    session, which starts afresh each day); "" when it has none (a scheduled run, a request from Logos)."""
    store = getattr(_runner(), "session_store", None)
    try:
        for e in (store.list_sessions() if store is not None else []):
            if str(getattr(e, "session_id", "") or "") == session_id:
                return str(getattr(e, "session_key", "") or "")
    except Exception:
        pass
    return ""


def _load() -> None:
    try:
        with open(STORE, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            _held.update({k: v for k, v in data.items() if isinstance(v, dict) and v.get("conv") and v.get("print")})
    except (OSError, ValueError):
        pass


def _save() -> None:
    """Call with the lock held."""
    try:
        tmp = STORE + ".tmp"
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            json.dump(_held, f)
        os.replace(tmp, STORE)
    except OSError:
        pass


def _purge(now: float) -> bool:
    """Forget what has run out. Call with the lock held."""
    gone = [k for k, e in _held.items() if now >= float(e.get("until") or 0)]
    for k in gone:
        _held.pop(k, None)
    return bool(gone)


def held_in(conv: str, state: str = "") -> list:
    now = time.time()
    with _lock:
        if _purge(now):
            _save()
        return [dict(e) for e in _held.values() if e["conv"] == conv and (not state or e["state"] == state)]


def plain(text) -> str:
    """"yes", "no" or "": whether a message is plainly a yes or a no and nothing else. A reply's quoted lines and a
    note of Logos's after the words are not the person's words."""
    lines = [ln for ln in without_notes(text).split("\n") if not ln.lstrip().startswith(">")]
    words = re.sub(r"[^\w'\s-]", " ", " ".join(lines).lower().replace("’", "'")).split()
    if not words or len(words) > 6:
        return ""
    found, i = set(), 0
    while i < len(words):
        for n in (3, 2, 1):
            phrase = " ".join(words[i:i + n])
            kind = "yes" if phrase in YES else "no" if phrase in NO else "filler" if phrase in FILLER else ""
            if kind and len(words[i:i + n]) == n:
                found.add(kind)
                i += n
                break
        else:
            return ""
    return "no" if "no" in found else "yes" if "yes" in found else ""


def _decide(entry: dict, allow: bool, now: float) -> None:
    """Call with the lock held."""
    entry["state"] = "allowed" if allow else "declined"
    entry["until"] = now + (ALLOW_FOR if allow else DECLINED_FOR)
    _notes.setdefault(entry["conv"], []).append((allow, entry["what"]))


def decide(conv: str, sender: str, allow: bool, id: str = "", strict: bool = True) -> list:
    """The person's answer for what is held in ``conv``: the one action ``id`` names (a button), or all that wait
    there (a typed yes or no). Only from the person who was asked; ``strict`` (Matrix): a held action whose asker is
    not known is nobody's to answer. Returns the actions it settled."""
    now, done = time.time(), []
    with _lock:
        _purge(now)
        for e in list(_held.values()):
            if e["conv"] != conv or e["state"] != "pending" or (id and e["id"] != id):
                continue
            if (e.get("sender") or sender or strict) and e.get("sender") != sender:
                continue
            if not id and now - float(e.get("asked") or e["at"]) > TYPED_FOR:
                continue                                    # a bare "ok" long after the question is not about it
            _decide(e, allow, now)
            done.append(dict(e))
        if done:
            _save()
    for e in done:
        _log("allowed" if allow else "declined", by="button" if id else "typed", id=e["id"][:6])
        settle_card(e)
    return done


def incoming(event=None, gateway=None, **_):
    """``pre_gateway_dispatch``: every message event that comes in, as the adapter built it, before hermes decides
    anything about it. Remembers who wrote last in which conversation, and takes the person's answer: the button's
    field in the event's content, else a plainly typed yes or no. Never changes or drops the message."""
    try:
        source = getattr(event, "source", None)
        sender = str(getattr(source, "user_id", "") or "")
        chat = str(getattr(source, "chat_id", "") or "")
        conv = str(gateway._session_key_for_source(source) or "") if source is not None and gateway is not None else ""
        if not conv or not sender:
            return None
        with _lock:
            _inbound[conv] = {"sender": sender, "chat": chat, "thread": str(getattr(source, "thread_id", "") or ""),
                              "at": time.time()}
            if len(_inbound) > KEEP:
                for k in sorted(_inbound, key=lambda k: _inbound[k]["at"])[:len(_inbound) - KEEP]:
                    _inbound.pop(k, None)
        content = getattr(event, "raw_message", None)
        field = content.get(KEY) if isinstance(content, dict) else None
        if isinstance(field, dict) and "id" in field:
            if isinstance(field.get("id"), str) and isinstance(field.get("allow"), bool):
                if not decide(conv, sender, field["allow"], id=field["id"]):
                    _log("answer_ignored", why="nothing held by that id for this person here")
            return None
        word = plain(getattr(event, "text", ""))
        if word:
            decide(conv, sender, word == "yes")
    except Exception:
        logger.warning("web-confirm: an incoming message could not be read", exc_info=True)
    return None


# ── the question in the chat ──────────────────────────────────────────────────────────────────────────────────────

def _matrix_adapter(runner):
    for adapter in list((getattr(runner, "adapters", None) or {}).values()):
        if type(adapter).__name__ == "MatrixAdapter" or str(getattr(getattr(adapter, "platform", None), "value", "")) == "matrix":
            return adapter
    return None


def _threaded(content: dict, thread: str) -> dict:
    if thread:
        content["m.relates_to"] = {"rel_type": "m.thread", "event_id": thread, "is_falling_back": True,
                                   "m.in_reply_to": {"event_id": thread}}
    return content


def send(chat: str, content: dict, delay: float = 0.0, then=None) -> bool:
    """Hand one message to the gateway's loop, as the agent (never waits for it). ``then(event id)`` when sent.
    False when Matrix is not connected. Replaced in the tests."""
    import asyncio
    runner = _runner()
    adapter = _matrix_adapter(runner) if runner is not None else None
    loop = getattr(runner, "_gateway_loop", None)
    if adapter is None or loop is None or not loop.is_running() or not chat:
        return False

    async def go():
        if delay:
            await asyncio.sleep(delay)
        return await adapter._send_room_message(chat, content)

    fut = asyncio.run_coroutine_threadsafe(go(), loop)

    def done(f):
        e = f.exception()
        if e is not None:
            logger.warning("web-confirm: the question was not posted (%s)", type(e).__name__)
        elif then is not None:
            then(str(f.result() or ""))
    fut.add_done_callback(done)
    return True


def can_post(chat: str) -> bool:
    runner = _runner()
    loop = getattr(runner, "_gateway_loop", None)
    return bool(chat and runner is not None and _matrix_adapter(runner) is not None and loop is not None and loop.is_running())


def ask_card(entry: dict) -> bool:
    """The question, posted by the plugin under the agent's answer: its words, and the field the Logos chat draws
    Allow and Don't from. The id is all a press sends back."""
    words = CARD.format(what=entry["what"])
    content = _threaded({"msgtype": "m.text", "body": words, KEY: {"ask": {"id": entry["id"], "what": entry["what"]}}},
                        entry.get("thread") or "")

    def sent(event_id: str) -> None:
        with _lock:
            e = _held.get(entry["id"])
            if e is not None and event_id:
                e["event"] = event_id
                _save()
                settled = e["state"] != "pending"
            else:
                settled = False
        if settled:                                   # answered before the question had landed
            settle_card(dict(e))
    return send(entry.get("chat") or "", content, CARD_DELAY, sent)


def settle_card(entry: dict) -> bool:
    """The question rewritten once answered ("Allowed: ..."), so its buttons go, also after a typed answer."""
    if not entry.get("event") or not entry.get("chat"):
        return False
    words = (CARD_ALLOWED if entry["state"] == "allowed" else CARD_DECLINED).format(what=entry["what"])
    done = {"done": {"id": entry["id"], "state": entry["state"]}}
    content = {"msgtype": "m.text", "body": "* " + words, KEY: done,
               "m.new_content": {"msgtype": "m.text", "body": words, KEY: done},
               "m.relates_to": {"rel_type": "m.replace", "event_id": entry["event"]}}
    return send(entry["chat"], content)


# ── the turn ──────────────────────────────────────────────────────────────────────────────────────────────────────

def _new(turn_id="", platform="", person=True, sender="", parent="", conv="", chat="", thread="") -> dict:
    return {"turn": str(turn_id or ""), "platform": str(platform or ""), "person": bool(person), "sender": str(sender or ""),
            "parent": str(parent or ""), "conv": str(conv or ""), "chat": str(chat or ""), "thread": str(thread or ""),
            "touched": "", "asks": [], "held": [], "at": time.time()}


def _forget_old() -> None:
    if len(_sessions) > KEEP:
        for key in sorted(_sessions, key=lambda k: _sessions[k]["at"])[:len(_sessions) - KEEP]:
            _sessions.pop(key, None)


def turn_starts(session_id="", turn_id="", platform="", user_message="", sender_id="", parent_session_id="", **_):
    """``pre_llm_call``: a new turn carries no mark. What is held for the conversation stays held. The agent is told
    here what its person allowed or declined since its last turn."""
    if not session_id:
        return None
    session_id = str(session_id)
    words = str(user_message or "").strip() if isinstance(user_message, str) else user_message
    person = str(platform or "") not in JOB_PLATFORMS and not parent_session_id and bool(words)
    key = session_key(session_id)            # also for a turn nobody wrote: what is held there stays held for it
    conv = key or session_id
    with _lock:
        seen = dict(_inbound.get(key) or {}) if key else {}
    new = _new(turn_id, platform, person, seen.get("sender") or sender_id, parent_session_id, conv,
               seen.get("chat"), seen.get("thread"))
    with _lock:
        _sessions[session_id] = new
        _forget_old()
    if person and not seen and isinstance(user_message, str):
        # Not through Matrix (the house speaker, a request from Logos): no incoming event was seen, so the typed
        # answer is read from the turn's own message.
        word = plain(user_message)
        if word:
            decide(conv, new["sender"], word == "yes", strict=False)
    with _lock:
        notes = _notes.pop(conv, None) if person else None
    if not notes:
        return None
    return {"context": from_logos(" ".join((NOTE_ALLOWED if ok else NOTE_DECLINED).format(what=what) for ok, what in notes))}


def _record(session_id: str, turn_id: str = "") -> dict:
    """The session's record for the turn in hand; one that pre_llm_call never told us about is made here (nobody
    known to ask, so it is treated as having a person: it is told to ask). Call with the lock held."""
    rec = _sessions.get(session_id)
    if rec is None:
        rec = _sessions[session_id] = _new(turn_id, conv=session_id)
        _forget_old()
    elif turn_id and rec["turn"] and rec["turn"] != str(turn_id):
        # A turn whose start we did not see: the mark of the turn before does not hold.
        rec = _sessions[session_id] = _new(turn_id, rec["platform"], rec["person"], rec["sender"], rec["parent"],
                                           rec["conv"], rec["chat"], rec["thread"])
    return rec


def touch(session_id: str, turn_id: str = "", tool: str = "") -> None:
    if not session_id:
        return
    with _lock:
        rec = _record(session_id, turn_id)
        first = not rec["touched"]
        rec["touched"] = rec["touched"] or tool or "web"
        parent = _sessions.get(rec["parent"]) if rec["parent"] else None
        if parent is not None and not parent["touched"]:      # a helper's answer carries what it read to its parent
            parent["touched"] = "helper"
    if first:
        _log("touched", tool=tool, session=str(session_id)[:16])


def touched(session_id: str, turn_id: str = "") -> bool:
    with _lock:
        rec = _sessions.get(session_id)
        if rec is None or not rec["touched"]:
            return False
        return not (turn_id and rec["turn"] and rec["turn"] != str(turn_id))


def web_answered(tool_name="", session_id="", turn_id="", **_):
    """``post_tool_call`` and ``transform_tool_result``: a web tool has answered in this turn. Changes nothing."""
    tool = _named(tool_name, WEB_TOOLS)
    if tool:
        touch(str(session_id or ""), str(turn_id or ""), tool)
    return None


def check(tool_name="", args=None, session_id="", turn_id="", **_):
    """``pre_tool_call``: an action held for this conversation stays refused until its person allows it (then it
    runs, once); in a web-touched turn, a call with outside effect becomes held."""
    session_id, turn_id = str(session_id or ""), str(turn_id or "")
    if not session_id:
        return None
    found = describe(tool_name, args)
    if found is None:
        return None
    what, target = found
    tool = tool_of(tool_name)
    mark, now, web = _print(tool_name, target), time.time(), touched(session_id, turn_id)
    changed = False
    with _lock:
        rec = _sessions.get(session_id)
        conv = (rec["conv"] if rec is not None else "") or session_id
        if _purge(now):
            _save()
        # A yes for this kind of action is still unused, and this call is not the one it was for: the agent changed the
        # details after the yes. That is as good as a page asking again, so it is held like one, in any turn.
        approved = any(e["conv"] == conv and e["state"] == "allowed" and e.get("tool") == tool and e["print"] != mark
                       for e in _held.values())
        if rec is None and not web and not approved:
            return None
        rec = _record(session_id, turn_id)
        person, conv = rec["person"], rec["conv"] or session_id
        same = [e for e in _held.values() if e["conv"] == conv and e["print"] == mark]
        entry = next((e for e in same if e["state"] == "allowed"), None)
        if entry is not None:
            _held.pop(entry["id"], None)                    # once
            _save()
            verdict = "passed"
        elif any(e["state"] == "declined" for e in same):
            verdict = "declined"
        elif same:
            entry = same[0]
            if person and entry["id"] not in rec["asks"]:
                rec["asks"].append(entry["id"])             # asked again under this turn's answer
                entry["asked"] = now
            verdict, what = "waiting", entry["what"]
        elif not web and not approved:
            return None
        elif not person:
            if what not in rec["held"]:
                rec["held"].append(what)
            verdict = "nobody"
        else:
            changed = not web
            mine = sorted((e for e in _held.values() if e["conv"] == conv), key=lambda e: e["at"])
            for old in mine[:max(0, len(mine) - MOST_HELD + 1)]:
                _held.pop(old["id"], None)
            entry = {"id": secrets.token_urlsafe(12), "conv": conv, "sender": rec["sender"], "chat": rec["chat"],
                     "thread": rec["thread"], "print": mark, "what": what, "state": "pending", "at": now,
                     "asked": now, "tool": tool,
                     "until": now + HOLD_FOR, "event": ""}
            _held[entry["id"]] = entry
            rec["asks"].append(entry["id"])
            _save()
            verdict = "held"
    if verdict == "passed":
        _log("passed_after_yes", tool=base(tool_name), session=session_id[:16])
        return None
    _log(verdict, tool=base(tool_name), person=person, session=session_id[:16])
    words = {"held": ASK_CHANGED if changed else ASK, "waiting": WAITING, "declined": DECLINED, "nobody": NOBODY}[verdict]
    return {"action": "block", "message": words.format(what=what)}


def _asked(session_id: str, turn_id: str, take: bool) -> tuple:
    """(the record, the held actions this turn asked about that still wait). Call with the lock held."""
    rec = _sessions.get(session_id)
    if rec is None or (turn_id and rec["turn"] and rec["turn"] != str(turn_id)):
        return None, []
    waiting = [dict(_held[i]) for i in rec["asks"] if i in _held and _held[i]["state"] == "pending"]
    if take:
        rec["asks"] = []
    return rec, waiting


def answer(response_text="", session_id="", turn_id="", **_):
    """``transform_llm_output``: where no buttons can be shown (a scheduled run, a helper, a turn outside Matrix),
    the answer ends with one line saying what was not done or what waits, written here from the calls themselves.
    None leaves the answer as it is. In a Matrix chat the question is a message of its own (:func:`turn_ends`)."""
    session_id, text = str(session_id or ""), str(response_text or "")
    with _lock:
        rec, waiting = _asked(session_id, str(turn_id or ""), take=False)
        if rec is None:
            return None
        if rec["person"]:
            if not waiting or can_post(rec["chat"]):
                return None
            rec["asks"] = []
            lines, form = [e["what"] for e in waiting], LINE
        else:
            lines, form, rec["held"] = list(rec["held"]), JOB_LINE, []
    if not lines or not text.strip() or text.lstrip().startswith(FAILURE_MARKER):
        return None
    line = form.format(what="; ".join(lines[:4]) + ("; and more" if len(lines) > 4 else ""))
    if form is JOB_LINE and text.strip() == "[SILENT]":
        return line
    return text.rstrip() + "\n\n" + line


def turn_ends(session_id="", turn_id="", **_):
    """``post_llm_call``: in a Matrix chat, each action this turn left waiting is asked about in a message of the
    plugin's own, under the answer. Not part of the answer, so no other plugin's rewrite of the answer can drop it."""
    with _lock:
        rec, waiting = _asked(str(session_id or ""), str(turn_id or ""), take=True)
    for entry in waiting[:4]:
        if not ask_card(entry):
            _log("question_not_posted", id=entry["id"][:6])
    return None


def register(ctx):
    _load()
    ctx.register_hook("pre_gateway_dispatch", incoming)
    ctx.register_hook("pre_llm_call", turn_starts)
    ctx.register_hook("post_tool_call", web_answered)
    ctx.register_hook("transform_tool_result", web_answered)
    ctx.register_hook("pre_tool_call", check)
    ctx.register_hook("transform_llm_output", answer)
    ctx.register_hook("post_llm_call", turn_ends)
