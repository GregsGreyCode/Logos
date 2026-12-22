"""Talk to an agent through a Home Assistant voice speaker (Voice tab, stories V1.1 and V3.2).

Home Assistant's Assist pipeline turns speech into words, hands the words to its conversation
agent and reads the answer out. The ``logos`` Home Assistant integration (repo
``logos-voice-pe``, ``custom_components/logos``) is that conversation agent: it posts the
words here and speaks what comes back.

    POST /api/v2/voice/converse
    Authorization: Bearer <token from ~/.config/logos/voice-converse.token>
    {"text": "...", "language": "en", "device_id": "...", "conversation_id": "..."}
    -> {"speech": "...", "conversation_id": "...", "continue": true|false, "agent": "household"}

- **The agent called answers (VW.1).** The one whose name woke the speaker ("Hey Juno"), noted
  by the wake word service (gateway/wake_host.py); a follow-up stays with it. Otherwise the
  Household agent, unless ``LOGOS_VOICE_AGENT`` names another.
- **One conversation per speaker per day.** A follow-up ("and tomorrow?") keeps the context.
- **Spoken answers.** The agent is told the words will be read aloud: a few short sentences,
  no Markdown. Whatever Markdown slips through is taken out before speaking.
- **In French or English (V3.4).** Whichever the person spoke (gateway/speech_lang.py; Home
  Assistant's pipeline says English whatever is said): the agent is asked to answer in French when
  the words were French, and a French answer is read by the agent's French voice.
- **Follow-ups (V3.2).** When the answer ends in a question, ``continue`` is true and the speaker
  listens again without the wake word.
- **It never leaves the speaker waiting long.** After ``WAIT_S`` the person hears that the answer
  will be in the chat; the run carries on and its answer is kept in the agent's session.
- **Quick commands (1 Dec).** "Kitchen lights off" is done at once by Logos, without the agent
  (gateway/fast_home_api.py): "Done: kitchen lights off.", and the conversation closes. "Undo" or "no, the
  lounge" within two minutes puts it right. A lights command the agent answers never ends with an offer of
  more help; when its words could become a quick command it ends with "Want me to remember “…” for the
  lounge lights?" (added by the agent's logos-fast-home plugin), so the speaker listens for the yes or no,
  which Logos answers itself.
- **One token for the speaker**, made on first start in ``~/.config/logos/voice-converse.token``
  (0600). Home Assistant holds a copy. Nothing else can use this path.
- **The words are never logged**: only the agent, the device, how long it took and the outcome.
- **What handled each request is kept** (6 Dec, gateway/request_record.py): Logos itself (a timer, the time, a
  routine, a list, a quick command) or the agent, each stage it went through and how it ended, in fixed words.
  Before a request is handed to the agent Logos looks whether the model can answer at all
  (gateway/model_ready.py); when the AI computer is off, or busy with a game, it says so at once, with that
  reason. Activity shows each request; the agent can read its own (``recent_requests``).
- **How fast it answers is measured** (``/metrics``, 27 Nov: to watch it improve with a better
  GPU). Every spoken turn goes into ``logos_voice_turn_seconds`` (agent, model, first turn of the day
  or a follow-up, outcome). A fixed check asks the same two questions every night at
  ``LOGOS_VOICE_PROBE_AT`` (default 04:30; ``off`` turns it off), one in a fresh conversation and one
  follow-up, so the numbers stay comparable whatever people asked that day:
  ``logos_voice_probe_seconds``.
"""
from __future__ import annotations

import asyncio
import hmac
import json
import logging
import os
import re
import secrets
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping, Optional

from gateway.stt import NOTHING_HEARD, UNCLEAR as UNCLEAR_HEARD
from gateway import (fast_home, impostor, speaker_front, speaker_gate, misheard, presence, speaker_privacy, speaker_tests, speaker_tv, speaker_voice, speech_lang,
                     turn_origin, voice_id, voice_learn, wake_host)

logger = logging.getLogger(__name__)

PATH = "/api/v2/voice/converse"
TOKEN_FILE = "voice-converse.token"
DEFAULT_AGENT = "household"
WAIT_S = 45.0          # Home Assistant waits; a person standing at a speaker should not wait longer
MAX_TEXT = 2000        # one spoken request; anything longer is not speech
MAX_SPOKEN = 700       # about 45 seconds read aloud

BUCKETS = (2, 4, 6, 8, 10, 15, 20, 30, 45, 60)
PROBE = ("What day is it today?", "And what time is it?")   # never change: the point is comparability
PROBE_AT_ENV = "LOGOS_VOICE_PROBE_AT"
PROBE_AT = "04:30"

SLOW = "That's taking me a while. I'll put the answer in our chat."
DOWN = "I can't reach my agent right now. Try again in a minute."
FAILED = "Sorry, something went wrong while I was working that out."
#: 7 Dec: an answer that is all "Details:" (the model copied that from its earlier replies) has nothing to read out;
#: the details stay off the speaker (they may be private), and this is said instead of FAILED.
ONLY_IN_CHAT = "I've put the answer in our chat."
#: 7 Dec, speaker test unclear_sorry (gateway/speaker_tests.py): woken for certain, speech heard and no words made of it
#: (gateway/stt.py sends UNCLEAR_HEARD). Before, the speaker said nothing and kept no record.
DID_NOT_CATCH = "Sorry, I didn't catch that."
#: An agent whose "Answers at the speaker" is at No access in Settings › Permissions, reached all the same (the
#: speaker's own wake word, a held button, a follow-up): this, and nothing is asked of it.
#: A household admin may change Permissions too (rbac ``permissions_edit``), so both are named.
TURNED_OFF = {"en": "I don't have permission to answer at the speaker. Your household admin, or whoever manages Logos, "
                    "can allow it, in Settings, under Permissions.",
              "fr": "Je n'ai pas la permission de répondre sur l'enceinte. L'admin de ton foyer, ou la personne qui gère "
                    "Logos, peut l'autoriser, dans Réglages, Permissions."}
#: The same, for someone who spoke French.
FRENCH = {
    SLOW: "Ça me prend un moment. Je mettrai la réponse dans notre conversation.",
    DOWN: "Je n'arrive pas à joindre mon agent. Réessaie dans une minute.",
    FAILED: "Désolé, quelque chose s'est mal passé.",
    ONLY_IN_CHAT: "J'ai mis la réponse dans notre conversation.",
    DID_NOT_CATCH: "Désolé, je n'ai pas compris.",
}

#: 7 Dec, speaker test fillers_silent: one of these alone after the name is not a request (it was "So." or "Um." before
#: the person changed their mind, or the wake was the only thing meant). Not answered, unless the last answer asked
#: something ("Yes", "OK" are answers then; they are never here anyway).
FILLERS = {"so", "um", "umm", "uh", "uhh", "uhm", "erm", "er", "hmm", "hm", "mm", "mmm", "okay", "ok", "right",
           "yeah", "well", "oh", "ah", "huh", "alright", "euh", "bon", "ben", "bah", "alors", "hein", "voila"}


def filler_only(words: str) -> bool:
    """The words, without the wake word, are one filler ("So.", "Um…", "Okay.")."""
    t = re.sub(r"[^\w\s']", " ", str(words or "").lower()).split()
    return len(t) == 1 and t[0] in FILLERS


#: The cue for the speaker's lights, sent with no words when the model cannot answer (16 Dec).
RING_CANNOT = "cannot"


INSTRUCTIONS = (
    "This message was spoken aloud to the house speaker and your reply will be read out by a "
    "text-to-speech voice. Whoever is speaking has not been identified: it may be someone who "
    "lives here or a guest. Reply in plain spoken words, in the language they spoke (English or French), in one "
    "to three short sentences. Use no "
    "Markdown, lists, tables, emoji, links or code. Say numbers and times the way a person "
    "would. If the request needs long work or a long answer, do it, say in one sentence that "
    "the details are in the chat, and keep the spoken part short. If you need something from "
    "the person to go on, end with one short question. Offer more help (\"anything else?\") at most once in a "
    "conversation, never again after that. When they say they are done (no, that's all, thanks, stop), say "
    "a short goodbye with no question. Answer promptly; don't deliberate at length. "
    "Your reply is the whole answer: nothing is said after it, so never say you will look something up, "
    "check or come back later; look it up now, with your tools, and say what you found, or say plainly "
    "that you cannot. Speech-to-text mishears names and places: if a word looks wrong (a place that does "
    "not fit), say what you understood in the answer so the person can correct you."
)
#: A follow-up heard without the agent's name: it may not have been said to it at all.
NOT_FOR_ME = "[not for me]"          # gateway/speaker_gate.py TOKEN
#: 16 Dec, speaker test ignore_overheard: said on every turn that did not follow a question (a follow-up has
#: MAYBE_NOT_FOR_YOU). Short commands and questions are always for it.
NOT_FOR_ME_RULE = (
    f"If what was heard does not read as said to you (people talking to each other, a TV, half a sentence), reply "
    f"with exactly {NOT_FOR_ME} and nothing else; then nothing is said, posted or kept. A short question or command "
    "is always meant for you: answer it.")
#: The agent said a timer was set (or what is left on one) with no timer tool in the turn (7 Dec,
#: gateway/timers_api.py ``instead``): Logos set it or read the real timers itself, or said it was not set.
TIMER_BY_LOGOS, TIMER_UNBACKED = "timer_by_logos", "timer_unbacked"
MAYBE_NOT_FOR_YOU = (
    "This was heard right after your last answer, without your name: it may not have been said to you (a TV, "
    f"people talking to each other). If it plainly was not meant for you, reply with exactly {NOT_FOR_ME} and "
    "nothing else; then nothing is said or posted.")
#: 16 Dec, speaker test tv_tell_agent: said only on a turn that reaches the agent while the speaker's TV is on (read only:
#: gateway/speaker_tv.py), beside the rule above, never in an agent's personality.
TV_ON_RULE = (
    "The TV is on in the room, so what follows the request may be TV speech: act on the request at the start and ignore "
    f"what does not belong to it. If nothing in it is a request to you, the {NOT_FOR_ME} rule applies.")
IN_FRENCH = "They spoke French: reply in French."
#: 8 Dec: after one French-sounding mishearing the household agent kept answering in French to English requests (its
#: conversation was in French). Said on every English turn.
IN_ENGLISH = "They spoke English: reply in English."
#: A language switched off for this agent in Settings › Speaker: the answer comes in its main language.
ANSWER_IN = "They spoke {heard}, which you do not speak at the speaker: reply in {lang}."


def _config_dir(env: Mapping[str, str]) -> Path:
    base = env.get("XDG_CONFIG_HOME") or os.path.join(env.get("HOME", str(Path.home())), ".config")
    return Path(base) / "logos"


def token(env: Optional[Mapping[str, str]] = None) -> str:
    """The speaker's token: made once, owner-only, beside Logos's other keys."""
    path = _config_dir(env if env is not None else os.environ) / TOKEN_FILE
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            time.sleep(0.1)
        else:
            with os.fdopen(fd, "w") as f:
                f.write(secrets.token_urlsafe(32) + "\n")
    return path.read_text().strip()


def authorised(header: str, env: Optional[Mapping[str, str]] = None) -> bool:
    given = header[7:].strip() if header.startswith("Bearer ") else ""
    return bool(given) and hmac.compare_digest(given.encode(), token(env).encode())


_SAFE = re.compile(r"[^A-Za-z0-9_-]")


def _up_marks(env: Optional[Mapping[str, str]] = None) -> Path:
    env = os.environ if env is None else env
    return Path(env.get("XDG_STATE_HOME") or Path(env.get("HOME") or Path.home()) / ".local" / "state") / "logos" / "agent-up"


def note_up(agent: str, env: Optional[Mapping[str, str]] = None, at: Optional[float] = None) -> None:
    """An agent is being (re)created: its speaker conversations start afresh. Never raises."""
    try:
        folder = _up_marks(env)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / _SAFE.sub("-", agent)).write_text(f"{int(at if at is not None else time.time())}\n")
    except OSError:
        pass


def _fresh_mark(agent: str, device: str, env: Optional[Mapping[str, str]] = None) -> Path:
    dev = _SAFE.sub("-", device or "speaker")[:40] or "speaker"
    return _up_marks(env).parent / "speaker-fresh" / f"{_SAFE.sub('-', agent)}--{dev}"


def note_fresh(agent: str, device: str, env: Optional[Mapping[str, str]] = None, at: Optional[float] = None) -> None:
    """This speaker's conversation with the agent starts afresh from now (5 Dec: an answer that was wrong and not
    said must not stay in the conversation the next turns build on). Never raises."""
    try:
        mark = _fresh_mark(agent, device, env)
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.write_text(f"{int(at if at is not None else time.time())}\n")     # never rounded up: a mark in the future is not yet used
    except OSError:
        pass


def session_for(agent: str, device: str, now: Optional[datetime] = None, env: Optional[Mapping[str, str]] = None) -> str:
    """One hermes session per speaker per day: follow-ups keep their context, and a new day
    starts afresh (like the agents' own 03:00 reset). So does a restart of the agent that day
    (4 Dec: a session keeps the instructions it began with, so after a restart that gave the agent
    a new tool the speaker went on saying it had none): the time of the last one is in the name. So does
    :func:`note_fresh` for one speaker."""
    now = now or datetime.now()
    day = now.strftime("%Y%m%d")
    dev = _SAFE.sub("-", device or "speaker")[:40] or "speaker"
    tag = ""
    for mark in (_up_marks(env) / _SAFE.sub("-", agent), _fresh_mark(agent, device, env)):
        try:
            up = datetime.fromtimestamp(float(mark.read_text().strip()))
        except (OSError, ValueError, OverflowError):
            continue
        if up.strftime("%Y%m%d") == day and up <= now:
            tag = max(tag, f"-r{up:%H%M%S}")          # the later of the two: the agent's restart, this speaker's fresh start
    return f"voice-{_SAFE.sub('-', agent)}-{dev}-{day}{tag}"


_FENCE = re.compile(r"```.*?```", re.S)
_LINK = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_OFFER = re.compile(r"\[[^\]]*\]\(#/buy/of_[0-9a-f]{24}\)")      # a Buy card: in the chat, not read out
_URL = re.compile(r"https?://\S+")
_MARKS = re.compile(r"(\*\*|__|\*|`|^#{1,6}\s+|^>\s?|^\s*[-*•]\s+|^\s*\d+[.)]\s+)", re.M)
_EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿️]")


def spoken(text: str) -> str:
    """What the speaker should say: no Markdown, links or emoji, one paragraph, not too long."""
    t = _FENCE.sub(" ", str(text or ""))
    t = _OFFER.sub("", t)
    t = _LINK.sub(r"\1", t)
    t = _URL.sub("", t)
    t = _MARKS.sub("", t)
    t = _EMOJI.sub("", t)
    lines = [ln.strip() for ln in t.splitlines() if ln.strip()]
    # A list read aloud: each item becomes its own sentence.
    t = " ".join(ln if ln[-1] in ".!?:;," else ln + "." for ln in lines)
    t = " ".join(t.split())
    if len(t) > MAX_SPOKEN:
        cut = t[:MAX_SPOKEN]
        end = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "))
        t = (cut[: end + 1] if end > MAX_SPOKEN // 2 else cut.rsplit(" ", 1)[0] + ".") + \
            " The rest is in the chat."
    return t


def _people() -> dict:
    """username -> display name of everyone who can sign in (whom a speaker could claim to be)."""
    try:
        import gateway.auth.db as auth_db
        return {u["username"]: str(u.get("display_name") or u["username"].capitalize())
                for u in auth_db.list_users(limit=100)[0] if u.get("username")}
    except Exception:
        return {}


async def check_claim(app: Any, session_id: str, text: str, who: Any, agent: str,
                      definition: Mapping[str, Any]) -> tuple:
    """(username the speaker falsely claims to be, or None; the extra instruction for the agent)."""
    people = await asyncio.to_thread(_people)
    claim = impostor.claimed(text, people)
    suspect = claim or impostor.suspect_for(app, session_id)
    if not suspect:
        return None, ""
    prints = await asyncio.to_thread(voice_id.load_prints)
    if suspect not in prints or prints[suspect].state != voice_id.vp.ACTIVE:
        # VO.3: their voice print is still learning (or there is none), so the voice cannot be judged yet. Not
        # an alarm; and nothing private is unlocked by the claim (that needs an ACTIVE, recognised person, D2).
        return None, ""
    threshold = prints[suspect].threshold_for(voice_id.vp.SPEAKER)
    if impostor.verified(who, suspect, threshold):
        return None, ""                                    # it clearly is them
    if impostor.mark(app, session_id, suspect) and claim:
        shown = str((definition or {}).get("display_name") or agent)
        asyncio.ensure_future(impostor.alert(app, suspect, agent, shown))
    name = people.get(suspect) or voice_id.display_name(suspect)
    return suspect, impostor.rule(name, suspect in prints)


def without_wake(text: str, agent: str, definition: Mapping[str, Any]) -> str:
    """The words without the name that woke the speaker ("Hey Juno, what's on?" -> "what's on?").
    Home Assistant keeps the audio from just before the wake word, so the name is often heard too."""
    try:
        phrases = sorted((p["phrase"] for p in wake_host.phrases_of(agent, definition or {})), key=len, reverse=True)
    except Exception:
        return text
    for phrase in phrases:
        words = r"\W+".join(re.escape(w) for w in phrase.split())
        cut = re.sub(rf"^\W*{words}\b[\s,.!?:;-]*", "", text, count=1, flags=re.I)
        if cut != text:
            return cut if cut.strip() else text
    # The name misheard (2 Dec: "turn on the kitchen" went to the model, which was off, and nothing happened):
    # speech-to-text writes the wake word as it hears it ("Hi Home", "Okay Home", "Hey Holm", "A home.", "Hey hum"),
    # and what is left in front stops a quick command being recognised. A greeting and a word that sounds like one of
    # the agent's names, at the very start, are taken off too.
    m = _GREETING_NAME.match(text)
    if m and any(_sounds_like(m.group("name"), p.split()[-1]) for p in phrases):
        cut = text[m.end():]
        return cut if cut.strip() else text
    return text


_GREETING_NAME = re.compile(r"^\W*(?:hey|hay|hi|hiya|hello|ok|okay|oi|a|eh)\W+(?P<name>[^\W\d_]+)[\s,.!?:;-]+", re.I)


def _sounds_like(heard: str, name: str) -> bool:
    """A misheard name: the same first letter, and at most two letters different for a short name ("Holm", "hum" for
    Home), one in three for a longer one."""
    a, b = heard.casefold(), name.casefold()
    if not a or not b or a[0] != b[0] or abs(len(a) - len(b)) > 2:
        return False
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1] <= (2 if len(b) <= 5 else len(b) // 3)


#: Quoted words in an answer (what they asked, a name): a question mark inside is not a question to them.
_QUOTED = re.compile(r"“[^”]*”|\"[^\"]*\"|«[^»]*»")


def expects_reply(text: str) -> bool:
    """The answer asks them something: a question anywhere in it, not only at the end (8 Dec: "Would you like me to
    turn on the living room lights? I can set them warm. Let me know!" closed the mic). A question in quotes does not
    count, nor an offer of more help unless it ends the answer."""
    text = str(text or "")
    if text.rstrip().rstrip('"\'”’)').endswith("?"):
        return True                                  # as before: ends by asking (the one offer of more help too)
    return "?" in drop_offers(_QUOTED.sub("", text))


#: What people say to end a conversation with the speaker (then it stops listening).
CLOSINGS = re.compile(r"^\W*(no,? )?(thanks|thank you|cheers|that'?s (all|it|everything|fine|great)|"
                      r"no thanks|nothing( else)?|never ?mind|stop|cancel|goodbye|bye|good ?night|ok(ay)?,? thanks|"
                      r"no|nope|no,? (that'?s|i'?m) (all|it|good|fine|done)|(i'?m|all) (good|done|fine)|that'?ll do|"
                      r"(ok(ay)?,? )?stop( (it|there|now|talking|please))?|arr[eê]te|stop merci|"
                      r"merci|non merci|c'est tout|rien|au revoir|bonne nuit|laisse tomber)\b[\W]*$", re.I)


#: Offers of more help at the end of a spoken answer: dropped before speaking, so they never ask again.
OFFERS = re.compile(r"\s*(is there )?(anything|something) else( (i can|you'?d like|you want|you need)[^.?!]*)?\?\s*$|"
                    r"\s*(can|may|shall) i (help|do) (you )?(with )?anything else[^.?!]*\?\s*$|"
                    r"\s*let me know if [^.?!]*[.!]?\s*$|"
                    r"\s*(autre chose|y a-t-il autre chose|je peux faire autre chose)[^.?!]*\?\s*$", re.I)


#: Turns closer together than this are one conversation: an offer of more help is made once in it.
OFFER_GAP_S = 180.0


def has_offer(said: str) -> bool:
    return bool(OFFERS.search(str(said or "")))


def drop_offers(said: str) -> str:
    """Take a trailing "anything else?" off a spoken answer (30 Nov: once is fine, again is
    annoying, so the second offer in a conversation is dropped)."""
    out = str(said or "")
    for _ in range(2):
        cut = OFFERS.sub("", out).rstrip()
        if not cut or cut == out:
            break
        out = cut
    return out or str(said or "")


#: Told to go away: the mic is not opened again (1 Dec: the TV kept a conversation going for ten minutes;
#: "shut up", "I'm not talking to you" were each answered and the speaker went on listening).
DISMISSALS = re.compile(r"\b(shut up|be quiet|keep quiet|quiet now|stop (talking|listening)|go away|leave (me|us) alone|"
                        r"(i'?m|we'?re|i am|we are|no ?one'?s|nobody'?s|no one is|nobody is) not? ?talking to you|"
                        r"(i was|we were)n'?t talking to you|(i|we) (wasn'?t|weren'?t|was not|were not) talking to you|"
                        r"(i|we) didn'?t (ask|call|talk to) you|not (talking|speaking) to you|tais[- ]toi|taisez[- ]vous|chut)\b", re.I)
#: Follow-ups heard in a row without the wake word: after this many the speaker waits for its name again.
#: 10 Dec: 3, was 2 ("play", "play more music", then the agent's question was asked with the mic closed).
MAX_FOLLOWUPS = 3
#: 10 Dec: the speaker asked something ("Whose Spotify: Alex's or Robin's?") and the answer came as speech with no
#: words made of it ("Alex's", twice): it says it did not catch that and listens once more, the question still
#: open. Once per question, and only this soon after it. speaker -> the question (when asked) already said sorry for.
UNCLEAR_ANSWER_S = 20.0
_sorry_for: dict = {}
#: A follow-up without the wake word is answered only this soon after the last answer (its speaking, Home
#: Assistant listening again and the person answering fit well inside it).
FOLLOW_WINDOW_S = 30.0
_chains: dict = {}          # speaker -> (follow-ups in a row, when the last answer was given), like wake_host's state
_asked_last: dict = {}      # speaker -> when its last answer asked something (7 Dec: a filler may answer it)
ASKED_WINDOW_S = 120.0
#: 7 Dec, speaker test learn_from_retries: the last request on a speaker that went wrong (Logos did not do it and the
#: agent made no house call that worked): speaker -> (when it was answered, the agent, its words without the wake word).
#: Said again within RETRY_LEARN_S in words a quick command did at once, its words are learnt as another wording of it
#: (gateway/fast_home_api.py FastHome.learn_from_retry). In memory only, one per speaker.
_failed: dict = {}
RETRY_LEARN_S = 25.0
#: 7 Dec, speaker test firm_second_try (gateway/misheard.py): "Sorry, I couldn't do that. Did you mean the balcony
#: light?" said by Logos: speaker -> (when, the agent, the guess). A yes within GUESS_WINDOW_S does it as a quick
#: command, a no ends it; anything else drops it. In memory only, one per speaker.
_guessed: dict = {}
GUESS_WINDOW_S = 60.0
#: 8 Dec: the agent asked "Would you like me to turn on the balcony light?" (heard: "Balcony."), the answer was "I meant
#: that.", and it said the light was on with no call. The reply alone is no command, so the firm try never looked: a
#: reply to the agent's own question is judged with that question. speaker -> (when, the question). In memory only.
_asked_back: dict = {}
ASKED_BACK_S = 90.0
#: The house actions a turn of the agent's may have done (gateway/claim_guard.py families): one that worked is no failure.
HOUSE_FAMILIES = {"light", "switch", "scene"}


def keep_listening(heard: str, said: str, followups: int = 0) -> bool:
    """Listen again only when the answer asks something back ("Which room?", the one offer of more help), unless
    they have just closed the conversation ("thanks", "that's all") or told it to go away, or it has already
    listened again ``MAX_FOLLOWUPS`` times in a row without being called by name (1 Dec: a TV show kept it
    talking). A correction ("no, Clacton") starts with the wake word. Silence ends it too."""
    heard = str(heard or "").strip()
    if CLOSINGS.match(heard) or DISMISSALS.search(heard):
        return False   # closed, or sent away: a goodbye that ends in a question must not open the mic again
    # Only when the answer needs one (1 Dec: "it should only reopen if the context requires it"): a question
    # back ("Which room?"). A statement ends it; a correction starts with the wake word again.
    if not expects_reply(said):
        return False
    return followups < MAX_FOLLOWUPS


class Stats:
    """Turn times in memory, as a Prometheus histogram (reset on restart, which Prometheus expects)."""

    def __init__(self) -> None:
        self.turns: dict = {}   # (agent, model, turn, outcome) -> [bucket counts..., sum, count]
        self.probe: dict = {}   # (agent, model, turn) -> (seconds, outcome, timestamp)
        self.missed: dict = {}  # agent -> turns that sounded like a quick command and were not one (never the words)
        self.basics: dict = {}  # intent -> the time, the date, the volume, a stop, answered without the model
        self.unbacked: dict = {}  # (agent, family) -> answers not said: a house action claimed, no call made (claim_guard)
        self.retried: dict = {}   # (agent, family) -> turns asked once more, with thinking (claim_guard.retry_for)
        self.handed_over: dict = {}  # agent -> short turns that answered NEED_MORE and went again with every tool

    def observe(self, agent: str, model: str, turn: str, outcome: str, seconds: float) -> None:
        row = self.turns.setdefault((agent, model, turn, outcome), [0] * len(BUCKETS) + [0.0, 0])
        for i, b in enumerate(BUCKETS):
            if seconds <= b:
                row[i] += 1
        row[-2] += seconds
        row[-1] += 1

    def render(self) -> str:
        from gateway.metrics import esc
        out: list[str] = []
        if self.turns:
            out += ["# HELP logos_voice_turn_seconds How long a question through the house speaker took to answer.",
                    "# TYPE logos_voice_turn_seconds histogram"]
            for (agent, model, turn, outcome), row in sorted(self.turns.items()):
                lab = f'agent="{esc(agent)}",model="{esc(model)}",turn="{turn}",outcome="{outcome}"'
                for i, b in enumerate(BUCKETS):
                    out.append(f'logos_voice_turn_seconds_bucket{{{lab},le="{b}"}} {row[i]}')
                out.append(f'logos_voice_turn_seconds_bucket{{{lab},le="+Inf"}} {row[-1]}')
                out.append(f"logos_voice_turn_seconds_sum{{{lab}}} {row[-2]:.3f}")
                out.append(f"logos_voice_turn_seconds_count{{{lab}}} {row[-1]}")
        if self.probe:
            out += ["# HELP logos_voice_probe_seconds The nightly fixed check: the same questions, fresh (first) and follow-up.",
                    "# TYPE logos_voice_probe_seconds gauge"]
            for (agent, model, turn), (sec, outcome, _) in sorted(self.probe.items()):
                out.append(f'logos_voice_probe_seconds{{agent="{esc(agent)}",model="{esc(model)}",turn="{turn}",outcome="{outcome}"}} {sec:.3f}')
            out += ["# HELP logos_voice_probe_timestamp_seconds When the nightly check last ran.",
                    "# TYPE logos_voice_probe_timestamp_seconds gauge"]
            for (agent, model, turn), (_, _, at) in sorted(self.probe.items()):
                out.append(f'logos_voice_probe_timestamp_seconds{{agent="{esc(agent)}",model="{esc(model)}",turn="{turn}"}} {int(at)}')
        if self.missed:
            out += ["# HELP logos_voice_quick_missed_total Turns at the speaker that sounded like a quick command and were not one.",
                    "# TYPE logos_voice_quick_missed_total counter"]
            for agent, n in sorted(self.missed.items()):
                out.append(f'logos_voice_quick_missed_total{{agent="{esc(agent)}"}} {n}')
        if self.basics:
            out += ["# HELP logos_voice_basics_total Time, date, volume and stop at the speaker, answered without the model.",
                    "# TYPE logos_voice_basics_total counter"]
            for intent, n in sorted(self.basics.items()):
                out.append(f'logos_voice_basics_total{{kind="{esc(intent.removeprefix("basic_"))}"}} {n}')
        if self.unbacked:
            out += ["# HELP logos_voice_unbacked_total Answers the speaker did not say: a house action claimed, no such tool call in the turn.",
                    "# TYPE logos_voice_unbacked_total counter"]
            for (agent, family), n in sorted(self.unbacked.items()):
                out.append(f'logos_voice_unbacked_total{{agent="{esc(agent)}",kind="{esc(family)}"}} {n}')
        if self.retried:
            out += ["# HELP logos_voice_retried_total Turns at the speaker asked once more, with thinking: no tool was called the first time.",
                    "# TYPE logos_voice_retried_total counter"]
            for (agent, family), n in sorted(self.retried.items()):
                out.append(f'logos_voice_retried_total{{agent="{esc(agent)}",kind="{esc(family)}"}} {n}')
        if self.handed_over:
            out += ["# HELP logos_voice_handed_over_total Short speaker turns that needed more tools and went again with all of them.",
                    "# TYPE logos_voice_handed_over_total counter"]
            for agent, n in sorted(self.handed_over.items()):
                out.append(f'logos_voice_handed_over_total{{agent="{esc(agent)}"}} {n}')
        return "\n".join(out) + ("\n" if out else "")


def model_of(definition: Mapping[str, Any]) -> str:
    return str(((definition or {}).get("model") or {}).get("default") or "unknown")


async def is_first(client: Any, session_id: str) -> bool:
    """No such session yet: this turn pays for reading the agent's whole instructions."""
    from gateway.hermes_client import HermesNotFoundError
    try:
        await client.get_session(session_id)
        return False
    except HermesNotFoundError:
        return True
    except Exception:
        return False


async def collect(client: Any, text: str, *, session_id: str, wait: float = WAIT_S,
                  instructions: str = INSTRUCTIONS, watch: Any = None, seen: Any = None) -> tuple[str, str]:
    """Run one turn and return (outcome, words). Outcome: ok, slow, failed, down. ``watch`` (a
    speaker_privacy.Watch) is told each tool the agent calls; so is ``seen`` (a claim_guard.Seen), which is also
    told when the run was followed to its end."""
    from gateway.hermes_client import HermesError

    try:
        run_id = await client.start_run(text, session_id=session_id, instructions=instructions)
    except HermesError as e:
        logger.warning("voice: could not start a run: %s", e)
        return "down", DOWN

    async def _gather() -> tuple[str, str]:
        parts: list[str] = []
        async for ev in client.stream_events(run_id):
            if ev.type == "token":
                parts.append(ev.text)
            elif ev.type == "tool_started":
                if watch is not None:
                    watch.see(ev.tool, ev.preview)
                if seen is not None:
                    seen.see(ev.tool, ev.preview)
            elif ev.type == "tool_completed":
                if watch is not None:
                    watch.result(ev.tool, ev.preview)
                if seen is not None:
                    seen.result(ev.tool, ev.preview)
            elif ev.type == "tool_failed":          # a command that failed backs no claim (claim_guard.Seen)
                if seen is not None:
                    seen.result(ev.tool, ev.preview, True)
            elif ev.type == "run_completed":
                if seen is not None:
                    seen.complete = True
                return "ok", (ev.text or "".join(parts))
            elif ev.terminal:
                return "failed", FAILED
        return ("ok", "".join(parts)) if parts else ("failed", FAILED)

    try:
        return await asyncio.wait_for(_gather(), timeout=wait)
    except asyncio.TimeoutError:
        # Not stopped: the run finishes in the agent and its answer stays in the session.
        return "slow", SLOW
    except HermesError as e:
        logger.warning("voice: run %s broke: %s", run_id, e)
        return "failed", FAILED


# ── thinking at the speaker (3 Dec) ─────────────────────────────────────────────────────────────────────────
# Since 27 Nov the model guard answers every speaker request without thinking (gateway/model_guard.py
# quick_for_speaker). The agent's "Think before answering at the speaker" setting (``speaker_think`` in its
# definition, Agents › Settings; per turn, no restart) chooses: "asked" (the default: no thinking unless the person
# asks for it, "think about it", "take your time", "réfléchis bien", "prends ton temps") or "always". A thinking
# turn carries THINK_RULE, whose words (model_guard.THINK_MARK) tell the guard to leave the request as hermes sent it.
# A turn without thinking is also asked for one or two sentences. Chat turns are not touched: they think as before.
THINK_ASKED, THINK_ALWAYS = "asked", "always"
THINK_CHOICES = (THINK_ASKED, THINK_ALWAYS)
SPEAKER_THINK_DEFAULT = THINK_ASKED
THINK_RULE = "Take your time with this one: think it through before you answer, then say the answer briefly."
SHORT_RULE = "Keep the spoken answer to one or two short sentences."
RETRY_MIN_S = 12.0     # a turn is asked once more (gateway/claim_guard.py retry_for) only with this much of WAIT_S left


def families_offered(definition: Mapping[str, Any]) -> list:
    """The claim guard's families this agent has house tools for (its ``house.domains``; lights and scenes by default)."""
    house = (definition or {}).get("house") or {}
    domains = house.get("domains") if isinstance(house, Mapping) else None
    return [d for d in (domains or ("light", "scene")) if d in ("vacuum", "light", "switch", "scene")]
ASKS_TO_THINK = re.compile(r"\b(think (about (it|this|that)|carefully|hard|it (through|over))|take your time|"
                           r"r[ée]fl[ée]chis(sez)?( bien)?|prends? ton temps|prenez votre temps)\b", re.I)


def think_mode(definition: Mapping[str, Any]) -> str:
    v = (definition or {}).get("speaker_think")
    return v if v in THINK_CHOICES else SPEAKER_THINK_DEFAULT


def thinks(definition: Mapping[str, Any], text: str) -> bool:
    """This speaker turn may think first: the agent is set to Always, or the person asked it to."""
    return think_mode(definition) == THINK_ALWAYS or bool(ASKS_TO_THINK.search(str(text or "")))


# ── a short prompt and only the speaker's tools (5 Dec) ─────────────────────────────────────────────────────────
# A replay of real speaker requests on 5 Dec: with the agent's whole instructions (some 24,000 tokens of soul,
# memory, skills and every tool) and no thinking, the model called the right tool 5 times in 12; with a short prompt
# and the house tools only, 11 in 12, in about a second. So a speaker turn that is about the house, the lists,
# timers, the weather or what is on the calendar goes out short: these words start with SHORT_MARK, which tells the
# model guard (gateway/model_guard.py short_for_speaker) to send the model only what follows them in the system
# message, and only the tools in its SPEAKER_TOOLS. hermes is not changed: it keeps its session and runs whatever
# tool the model calls, as before.
#
# Anything else keeps the whole prompt and every tool:
# - words that plainly need more (mail, messages, reminders, notes, the brain, changing the calendar, the web,
#   energy, skills, another agent): :data:`NEEDS_MORE`;
# - a turn that thinks (the agent's setting, or the person asked), and the second try of claim_guard's "once more";
# - and the hand-over: when a short turn finds it needs a tool it does not have, it answers exactly
#   :data:`NEED_MORE` (never said aloud, never posted), and the same request goes again at once, in the same
#   conversation, with the whole prompt and every tool.
# Off with ``LOGOS_SPEAKER_SHORT=off`` in the dashboard's environment (default on).
SHORT_ENV = "LOGOS_SPEAKER_SHORT"
SHORT_MARK = "You are answering at the house speaker with a short set of tools"   # model_guard.SHORT_MARK (a test checks)
NEED_MORE = "[need more]"
NEEDS_MORE = re.compile(
    r"\b(e-?mails?|mail|inbox|courriels?|messages?|texts?|tell (?!me\b|us\b)\w+|dis à|"
    r"remind(?:er|ers)?|rappelle|rappel|notes?|brain|cerveau|remember|souviens|search|cherche|recherche|look up|"
    r"google|internet|web|news|actualités?|documents?|docs?|files?|fichiers?|photos?|pictures?|vault|skills?|"
    r"noticeboard|energy|énergie|birthdays?|anniversar(?:y|ies)|anniversaires?|ask \w+ to|demande à)\b"
    r"|\b(add|put|book|schedule|move|cancel|change|delete|remove|plan|ajoute|mets|déplace|annule)\b.*"
    r"\b(calendar|diary|agenda|appointments?|meetings?|events?|rendez-vous|calendrier|réunion)\b", re.I)


def short_enabled(env: Optional[Mapping[str, str]] = None) -> bool:
    return (env if env is not None else os.environ).get(SHORT_ENV, "").strip().lower() not in ("0", "off", "false", "no")


def short_mode(text: str, thinking: bool, env: Optional[Mapping[str, str]] = None) -> bool:
    """This speaker turn goes out with the short prompt and the speaker's tools only (see above)."""
    return short_enabled(env) and not thinking and not NEEDS_MORE.search(str(text or ""))


def short_tools(definition: Mapping[str, Any]) -> list:
    """What the agent can do in a short turn, in words, from its definition (the guard passes only these tools)."""
    out = []
    house = (definition or {}).get("house") or {}
    if isinstance(house, Mapping) and house.get("enabled"):
        domains = house.get("domains") or ("light", "scene")
        out += [w for d, w in (("light", "the lights"), ("scene", "scenes"), ("switch", "switches and plugs"),
                               ("vacuum", "the robot vacuum"), ("device", "the other devices (TV, fans, dehumidifier)"),
                               ("todo", "the shared lists")) if d in domains]
    out.append("timers")
    out.append("routines")                     # 6 Dec, gateway/routines.py: its tools say what they are
    out.append("what happened to the last requests")    # 6 Dec, recent_requests (gateway/request_record.py)
    out.append("music from Spotify")                    # 10 Dec, the music tool (gateway/agent_music.py)
    cal = (definition or {}).get("calendar") or {}
    if isinstance(cal, Mapping) and cal.get("enabled"):
        out.append("reading the calendar")
    # The web reader's weather tool: a person's agent with the web, and the household agent, which reaches the reader
    # for the changes and has the weather there too (agent_runtime.HOUSEHOLD_READER_TOOLS). 9 Dec: it was left out, so
    # at the speaker Home was never told it could say the weather.
    from gateway import web_host
    if web_host.uses_web(definition or {}) or web_host.uses_changes(definition or {}):
        out.append("the weather")
    return out


def short_head(definition: Mapping[str, Any], agent: str, now: Optional[datetime] = None) -> str:
    """The short prompt's own part: who it is, the time, and the house rules a speaker turn needs. The voice
    instructions follow it as before."""
    d = definition or {}
    name = str(d.get("speaker_name") or d.get("display_name") or agent)
    now = now or datetime.now()
    can = short_tools(d)
    can = ", ".join(can[:-1]) + " and " + can[-1] if len(can) > 1 else can[0]
    return (
        f"{SHORT_MARK}: {can}. You are {name}, an assistant in this home. It is {now:%A} {now.day} {now:%B %Y, %H:%M}. "
        "Do what is asked straight away with the tool for it, without asking \"are you sure?\". Name rooms, "
        "scenes, switches and lists as the tools give them; when unsure of a name, list them first. A mood "
        "(\"make it cosy\") is a scene. \"Clean\" a room is hoover and mop, \"hoover\" or \"vacuum\" is hoover only; "
        "speech-to-text may write \"over\" or \"hover\" for \"hoover\". Never say a thing was done, or is on or off, "
        "unless a tool told you so in this turn. A house command is a one-time command: confirm it in a few words, "
        "with no offer of more help, and never name each light or device that was changed or what it is now set to "
        "(\"Done.\" or the room is enough) unless they ask which, or one failed. Music is the music tool, never a "
        "scene. No list named: shopping goes on the shopping list, jobs on the to-do list. "
        "Locks, heating, alarms and blinds are not set up. "
        + ('For what a named person is doing, call list_events with people "full". '
           if str(d.get("role") or "") == "household" and "reading the calendar" in short_tools(d) else "")
        + f"If the request needs anything you have no tool for here (mail, messages, reminders, notes, changing the "
        f"calendar, the web, what you remember or have written down about the household), reply with exactly "
        f"{NEED_MORE} and nothing else: it is then passed to you again with all your tools. Never say you have no "
        f"access to something or do not know it: reply {NEED_MORE}.")


def handed_over(words: Any) -> bool:
    """A short turn's answer that asks for the whole prompt and every tool."""
    return NEED_MORE in str(words or "").lower()


# ── a short turn that says it cannot, and a request about a brain page (22 Dec) ─────────────────────────────────
# A real request at the speaker, about something written on a page of the agent's brain: none of NEEDS_MORE's words
# was in it, so it went out short, and the model, with no tool for it, said it had no access to that instead of
# answering NEED_MORE. Two things now send such a request to the whole prompt:
# - an answer of a short turn that called no tool and says the agent does not know, has no access or cannot help
#   (:func:`gives_up`) is not said: it is handed over as NEED_MORE is, with :data:`NO_ACCESS_NOTE` after the
#   person's words and a line in the agent's chat (:func:`no_access_chat_note`) (speaker test
#   ``no_access_full``). A refusal about the house keeps its own second try (claim_guard.retry_for), and a request
#   that names a light, a device or a room is never handed over this way (the short turn has those tools);
# - a request that names a page of the agent's brain (a word of a page's or folder's name under topics/ or projects/,
#   :func:`names_topic`) is never short (speaker test ``brain_topics_full``). The names are read from the brain's
#   listing and kept :data:`TOPICS_S` seconds (:func:`topic_words_for`); a command stays short.
_NO_ACCESS = re.compile(
    r"\bi (?:don't|do not) (?:have|know|see|keep|hold)\b|\bi (?:have|hold|keep|see) no\b|\bi(?:'m| am) (?:unable|not able|not sure)\b|"
    r"\bi (?:can't|cannot|can not|couldn't|could not) (?:help|answer|find|tell|check|look|see|say|access|know|give)\b|"
    r"\bi can only\b|\bnot something i\b|\bno (?:access|information) (?:to|about|on)\b|"
    r"\bje n'ai (?:pas|aucune?)\b|\bje ne (?:sais|connais|peux|trouve|vois) pas\b|\baucune (?:information|idée)\b", re.I)
_NOT_SET_UP = re.compile(r"\b(?:(?:not|n't) (?:set up|connected|installed)|pas (?:configur|install|connect))", re.I)
NO_ACCESS_NOTE = ("(Logos: your last answer said you could not answer this. It came from a short set of tools and was "
                  "not said aloud. You now have every tool: look for the answer in your brain and with your tools, and "
                  "answer from what you find, before you say you do not know.)")


def no_access_chat_note(said: str) -> str:
    """For the agent's chat: the short turn's answer was not said aloud, and the request went again with every tool."""
    return (f"Not said aloud: “{said.strip()}” That was answered with the speaker's short set of tools, so Logos asked "
            "again with every tool.")


def gives_up(words: Any) -> bool:
    """The answer says the agent does not know, has no access or cannot help ("I don't have access to …", "I can only
    help with …", "Je ne sais pas"). Not one that asks something back ("I'm not sure which light you mean, …?"), nor
    one that says a thing is not set up (locks, heating: true with every tool)."""
    s = str(words or "").replace("\u2019", "'")
    return bool(_NO_ACCESS.search(s)) and "?" not in s and not _NOT_SET_UP.search(s)


TOPICS_S = 600.0                      # an agent's brain page names are kept this long for the speaker
TOPICS_RETRY_S = 60.0                 # a brain that could not be read is tried again after this long
TOPICS_WAIT_S = 0.5                   # the first reading may take this long of a request; after that never
TOPIC_FOLDERS = ("topics", "projects")
_TOPIC_WORD = re.compile(r"[a-zà-öø-ÿ]{3,}")
#: Never a topic on their own: everyday words, and the words of what a short turn does itself.
_TOPIC_STOP = frozenset("""
the and for with from into about what when where which who whose why how that this these those there here have has had
does did will would can could should are was were been being its our your their his her them they you not but any all
some one two new old next last first time times day days week weeks month months year years today tomorrow tonight
morning evening night now then please thanks out off down over under again more less much many very just also only
general misc other stuff things thing info notes note log logs changelog lessons readme open questions page pages
file files list lists todo shopping light lights lamp lamps scene scenes switch plug plugs timer timers alarm alarms
routine routines music song songs play weather calendar event events house home room rooms flat vacuum hoover robot
les des une pour avec dans sur que qui quoi quand comment est sont pas plus tout tous cette ces mon ton son nos vos
maison liste listes lumière lumières minuteur musique météo calendrier
""".split())
_topics: dict = {}                    # agent -> (read at, words)
_topics_busy: set = set()


def _stem(word: str) -> str:
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


def topic_words(pages: Any) -> frozenset:
    """The words that name a subject page of a brain: of each page's file name and folders under topics/ or projects/
    (``topics/boiler-service.md`` gives boiler and service). Dated names and everyday words are left out."""
    out = set()
    for p in pages or ():
        path = str((p or {}).get("path") or "") if isinstance(p, Mapping) else ""
        parts = path.lower().split("/")
        if len(parts) < 2 or parts[0] not in TOPIC_FOLDERS:
            continue
        for part in parts[1:]:
            if any(c.isdigit() for c in part):
                continue
            out.update(_stem(w) for w in _TOPIC_WORD.findall(part[:-3] if part.endswith(".md") else part)
                       if w not in _TOPIC_STOP and _stem(w) not in _TOPIC_STOP)
    return frozenset(out)


def names_topic(text: Any, words: Any) -> bool:
    """``text`` has a word that names a page of the brain (:func:`topic_words`), singular or plural."""
    if not words:
        return False
    return any(_stem(w) in words for w in _TOPIC_WORD.findall(str(text or "").lower()))


async def topic_words_for(app: Any, agent: str, clock: Any = time.monotonic) -> frozenset:
    """The agent's brain page words, from memory when read in the last :data:`TOPICS_S` seconds. Older: what is
    held is returned and the brain is read again behind it. Never read yet: waited for :data:`TOPICS_WAIT_S`
    at most. Never raises; a brain that cannot be read names nothing."""
    from gateway import agent_chat, brain_reader
    held = _topics.get(agent)
    if held is not None and clock() - held[0] < TOPICS_S:
        return held[1]

    async def read() -> None:
        try:
            runtime = agent_chat.runtime_of(app.get("sandbox_backend"))
            if runtime is None:
                raise LookupError("no runtime")
            listing = await asyncio.to_thread(brain_reader.list_index, runtime, agent)
            _topics[agent] = (clock(), topic_words((listing or {}).get("pages")))
        except Exception as e:                       # what is held stays; read again in TOPICS_RETRY_S, not at each request
            _topics[agent] = (clock() - TOPICS_S + TOPICS_RETRY_S, held[1] if held is not None else frozenset())
            logger.info("voice: %s's brain page names were not read (%s)", agent, type(e).__name__)
        finally:
            _topics_busy.discard(agent)

    if agent not in _topics_busy:
        _topics_busy.add(agent)
        task = asyncio.ensure_future(read())
        if held is None:
            try:
                await asyncio.wait_for(asyncio.shield(task), TOPICS_WAIT_S)
            except Exception:
                pass
    held = _topics.get(agent)
    return held[1] if held is not None else frozenset()


# ── speaking sooner (3 Dec) ───────────────────────────────────────────────────────────────────────────────
# Home Assistant's conversation agent answers once per turn, and an announcement (assist_satellite.announce) cancels
# the pipeline that is running (Home Assistant 2026.2, assist_satellite/entity.py async_internal_announce:
# ``await self._cancel_running_pipeline()``), so a filler sent that way would cut the real answer. Instead the
# integration may ask for the answer as it comes (``"stream": true``; LOGOS_VOICE_STREAM=1 here): a line of JSON per
# piece (application/x-ndjson), which it hands to Home Assistant's chat log as deltas, and Home Assistant streams them
# to the text to speech (docs/speaker.md, "Speaking sooner"):
#
#   {"type": "speech", "speech": "<words>", "filler": true}    nothing yet after FILLER_S: "One moment."
#   {"type": "speech", "speech": "<words>"}                    the first sentence, as soon as it is complete
#   {"type": "speech", "speech": "<words>"}                    the rest, once the answer is done
#   {"type": "end", "speech": "<the whole answer>", "conversation_id", "agent", "continue"}
#
# Only the first sentence goes early: the rest waits for the end, where an offer of more help may still be dropped.
STREAM_ENV = "LOGOS_VOICE_STREAM"
FILLER_S = 1.8
FILLER = {"en": "One moment.", "fr": "Un instant."}
THINKING_FILLER = {"en": "Let me think.", "fr": "Je réfléchis."}


def streaming_on(env: Optional[Mapping[str, str]] = None) -> bool:
    return (env if env is not None else os.environ).get(STREAM_ENV, "").strip().lower() in ("1", "on", "true", "yes")


def filler_for(lang: str, thinking: bool) -> str:
    words = THINKING_FILLER if thinking else FILLER
    return words.get(lang, words["en"])


#: Words before a full stop that do not end a sentence (English and French).
_ABBREV = {"mr", "mrs", "ms", "dr", "st", "mt", "jr", "sr", "vs", "approx", "fig",
           "mme", "mlle", "mm", "ste", "av", "bd", "env", "cf", "tél", "tel"}
_END = re.compile(r"([.!?…]+)((?:[ \u00a0\u202f]?[\"'”’»)\]])*)(\s+)")       # French: « … » with a space inside


def split_sentences(text: str) -> tuple[list, str]:
    """(complete sentences, what is left) of a growing answer. A sentence ends with . ! ? or … then a space (a
    French "Bonjour ! Ça va ?" too), not after an abbreviation ("Dr.", "M.", "Mme."), an initial, or when the next
    word starts in lower case."""
    out: list = []
    start = 0
    for m in _END.finditer(text):
        end = m.end()
        nxt = text[end:end + 1]
        if m.group(1) == ".":
            before = re.search(r"([^\W\d_]+|\d+)\.?$", text[start:m.start()] + "")
            word = before.group(1) if before else ""
            if word.casefold().replace(".", "") in _ABBREV or (len(word) == 1 and word.isalpha() and word.isupper()):
                continue
        if nxt and (nxt.islower() or nxt.isdigit()):
            continue
        piece = text[start:m.start() + len(m.group(1)) + len(m.group(2))].strip()
        if piece:
            out.append(piece)
        start = end
    return out, text[start:]


def first_sentence(text: str) -> str:
    done, _ = split_sentences(text)
    return done[0] if done else ""


def rest_after(full: str, said: str) -> str:
    """What is left to say of the whole answer ``full`` once ``said`` has been spoken: the rest when it starts with
    it, else all of it (what was said early was the agent's preamble before a tool, not the answer's start)."""
    norm = lambda s: " ".join(s.split())                                    # noqa: E731
    f, s = norm(full), norm(said)
    if s and f.startswith(s):
        return f[len(s):].strip()
    return f


async def answer_deltas(client: Any, text: str, *, session_id: str, instructions: str, seen: Any = None):
    """The answer's text as it is written (hermes ``message.delta``), then ``("done", final)`` or ``("failed", "")``.
    Yields ``("delta", text)`` pieces, ``("tool", (name, preview))`` as the agent calls a tool and
    ``("result", (name, preview of its result))`` as the tool completes (``("tool_failed", …)`` when the run marks it failed). ``seen`` (a claim_guard.Seen) is told
    when the run was followed to its end. Raises HermesError when the run cannot start."""
    run_id = await client.start_run(text, session_id=session_id, instructions=instructions)
    parts: list = []
    async for ev in client.stream_events(run_id):
        if ev.type == "token":
            parts.append(ev.text)
            yield "delta", ev.text
        elif ev.type == "tool_started":
            yield "tool", (ev.tool or "", ev.preview or "")
        elif ev.type == "tool_completed":
            yield "result", (ev.tool or "", ev.preview or "")
        elif ev.type == "tool_failed":
            yield "tool_failed", (ev.tool or "", ev.preview or "")
        elif ev.type == "run_completed":
            if seen is not None:
                seen.complete = True
            yield "done", (ev.text or "".join(parts))
            return
        elif ev.terminal:
            yield "failed", ""
            return
    yield ("done", "".join(parts)) if parts else ("failed", "")


async def speak_as_it_comes(deltas: Any, send: Any, *, filler: str, filler_after: float = FILLER_S,
                            wait: float = WAIT_S, clock: Any = time.monotonic,
                            watch: Any = None, seen: Any = None, hold: Any = None,
                            waits: Any = None) -> tuple[str, str, str, bool]:
    """Run a turn whose pieces are spoken as they come: ``send(words, filler)`` (awaited) says the filler after
    ``filler_after`` seconds with nothing to say yet (once), and the first sentence as soon as it is complete.
    Returns (outcome, the whole answer, what was already said of it, whether the filler was said). The caller says
    the rest (it may still change it: an offer dropped, the wording for French). ``deltas`` is
    :func:`answer_deltas` (or a fake in tests). ``watch`` (a speaker_privacy.Watch) is told each tool call and result; once it
    holds the answer (D2: private, and the phone is not home) nothing more is said here. ``seen`` (a
    claim_guard.Seen) is told each tool call too; a first sentence that says a house action was done while no call
    so far backs it is not said here: it waits for the end of the turn, where the caller knows (gateway/claim_guard.py).
    ``hold()`` true (7 Dec, speaker test firm_second_try): a command nothing has been done for yet, so its first sentence
    waits too (the turn may be asked once more), and so does one ``waits(first)`` is true for (22 Dec: a short turn that
    says it cannot). Any other first sentence is said at once, as before."""
    from gateway import claim_guard
    from gateway.hermes_client import HermesError
    started = clock()
    state = {"buf": "", "said": "", "filler": False, "waits": False}
    queue: asyncio.Queue = asyncio.Queue()

    async def pump() -> None:
        try:
            async for kind, piece in deltas:
                await queue.put((kind, piece))
                if kind not in ("delta", "tool", "result", "tool_failed"):
                    return
            await queue.put(("failed", ""))
        except HermesError as e:
            logger.warning("voice: the run broke: %s", e)
            await queue.put(("failed", ""))

    task = asyncio.ensure_future(pump())
    try:
        while True:
            left = wait - (clock() - started)
            if left <= 0:
                return "slow", SLOW, state["said"], state["filler"]
            timeout = left
            if not state["filler"] and not state["said"] and not state["buf"].lstrip().startswith("["):
                timeout = max(0.0, min(left, filler_after - (clock() - started)))
            try:
                kind, piece = await asyncio.wait_for(queue.get(), timeout=timeout)
            except asyncio.TimeoutError:
                if (not state["filler"] and not state["said"] and not state["buf"].lstrip().startswith("[")
                        and clock() - started >= filler_after - 1e-3):
                    state["filler"] = True
                    await send(filler, True)
                continue
            if kind == "done":
                return "ok", piece, state["said"], state["filler"]
            if kind == "failed":
                return "failed", FAILED, state["said"], state["filler"]
            if kind == "tool":
                if watch is not None:
                    watch.see(*piece)
                if seen is not None:
                    seen.see(*piece)
                continue
            if kind == "result":
                if watch is not None:
                    watch.result(*piece)
                if seen is not None:
                    seen.result(*piece)
                continue
            if kind == "tool_failed":           # a command that failed backs no claim (claim_guard.Seen)
                if seen is not None:
                    seen.result(*piece, True)
                continue
            state["buf"] += piece
            if watch is not None and watch.held:
                continue                     # private, the phone away: the rest is for the chat only
            # "[not for me]" (a follow-up not meant for it) is never spoken: anything starting with "[" waits.
            if not state["said"] and not state["waits"] and not state["buf"].lstrip().startswith("["):
                first = first_sentence(state["buf"])
                words = spoken(first) if first else ""
                if words and (claim_guard.looks_unbacked(first, seen) or claim_guard.looks_refusal(first, seen)
                              or (hold is not None and hold()) or (waits is not None and waits(first))):
                    state["waits"] = True        # "Hoovering the hall now." with no call yet: the end of the turn decides
                elif words:
                    state["said"] = first
                    await send(words, False)
    finally:
        if not task.done():
            task.cancel()          # not the run itself: it finishes in the agent and its answer stays in the session


# ── a turn the agent could not take (3 Dec) ─────────────────────────────────────────────
# Normally the agent posts each exchange at the speaker in its chat itself (infra/agent-plugins/logos-speaker-chat).
# When the AI computer is off or the agent cannot be reached it never gets the words, so nothing was posted and the
# request was lost. Now the turn is handed to the agent's logos-fast-home plugin, as a quick command's exchange is,
# and the agent's own Matrix client posts it in its home room, encrypted, as the same message (that plugin's
# content_for: "🔊 Heard at the house speaker:", the words quoted, then "Not done: …"), with the same phone alert
# rule (Settings › Notifications › At the house speaker).
#
# When the plugin is not asking just now (the agent is down), the turn is held (FastHome.queue_post(hold=True): up to
# a day, 20 per agent, kept over a restart of Logos) and posted when it asks again, saying when it was heard
# ("At 14:02. Not done: …"). Logos never sends it itself: it holds no keys for the room, so it could only send it
# unencrypted (3 Dec: "hold the speaker posts encrypted"). The words are never logged.
UNBACKED_NOTE_AFTER_S = 3.0
NOT_DONE = {"off": "Not done: the AI computer is off.", "game": "Not done: the AI computer is busy with a game.",
            "testing": "Not done: the model was being tested.",
            "down": "Not done: {name} could not be reached."}


LEFTOVER_KEPT = "speaker-kept.json"          # until 16 Dec the speaker kept requests here; none is kept any more
LEFTOVER_WAIT_S = 120.0


async def _clear_kept_file(app: Any) -> None:
    """Once, at start: a request kept before 16 Dec gets the ordinary "Not done" line in its agent's chat (no phone
    alert), and the file goes. Never the words in the log."""
    async def go() -> None:
        path = Path(os.environ.get("LOGOS_HOME") or str(Path(os.environ.get("HOME") or Path.home()) / ".logos")) / LEFTOVER_KEPT
        if not path.exists():
            return
        try:
            rows = [r for r in json.loads(path.read_text()) if isinstance(r, dict)]
        except (OSError, ValueError):
            rows = []
        waited = 0.0
        while (app.get("agent_links") is None or app.get("fast_home") is None) and waited < LEFTOVER_WAIT_S:
            await asyncio.sleep(1.0)
            waited += 1.0
        links, n = app.get("agent_links"), 0
        for r in rows:
            try:
                agent, words = str(r.get("agent") or ""), str(r.get("words") or "")
                if links is not None and agent and words.strip():
                    definition = await asyncio.to_thread(links.runtime.load, agent)
                    if await post_not_done(app, links.runtime, agent, definition, words, "off", str(r.get("who") or "")):
                        n += 1
            except Exception as e:
                logger.info("voice: a request kept before was not posted (%s)", type(e).__name__)
        try:
            path.unlink()
        except OSError as e:
            logger.warning("voice: the file of kept requests was not removed (%s)", type(e).__name__)
        logger.info("voice: %d request(s) kept before were told in their chats as not done; the file is gone", n)

    app["kept_file_task"] = asyncio.ensure_future(go())


def not_done_text(why: str, agent_name: str) -> str:
    return NOT_DONE[why].format(name=agent_name or "the agent")


async def post_not_done(app: Any, runtime: Any, agent: str, definition: Mapping[str, Any], heard: str, why: str,
                        username: str = "") -> str:
    """Hand a turn the agent did not take to its plugin, for its chat: "queued" (it is asking now), "held" (it will
    be posted when the plugin next asks), or "" (not posted: no words, no chat, no queue)."""
    from gateway import matrix_host as mh
    if not heard.strip():
        return ""
    try:
        if not (definition.get("matrix") or {}).get("home_room") or not mh.uses_matrix(definition):
            logger.info("voice: %s has no chat to post the turn it missed in", agent)
            return ""
        fast = app.get("fast_home")
        if fast is None:
            logger.info("voice: quick commands are not running, so the turn %s missed was not kept", agent)
            return ""
        who = await asyncio.to_thread(voice_id.display_name, username) if username else ""
        answer = not_done_text(why, str(definition.get("display_name") or agent))
        listening = fast.listening(agent)
        await asyncio.to_thread(fast.queue_post, agent, heard, answer, who, True, outcome="not_done", why=why)
        if listening:
            logger.info("voice: %s's turn that was not done (%s) handed to its plugin for its chat", agent, why)
            return "queued"
        logger.info("voice: %s's turn that was not done (%s) held until its plugin asks (%d waiting)", agent, why,
                    fast.held(agent))
        return "held"
    except Exception as e:                       # never the speaker's problem
        logger.warning("voice: the turn %s missed was not kept (%s)", agent, type(e).__name__)
        return ""


async def post_unbacked(app: Any, agent: str, definition: Mapping[str, Any], heard: str, said: str, family: str,
                        username: str = "", retried: bool = False, note: str = "") -> bool:
    """An answer the speaker did not say (it said a house action was done, and the turn sent none): told in the
    agent's chat, after its own post of the exchange, by the same hand-over as a quick command's (the agent's plugin
    posts it with its own client, encrypted, and notes it in the session, so the agent knows too). ``note``: the
    words for it, when not the claim guard's usual ones (a timer, 7 Dec). Never raises."""
    from gateway import claim_guard, matrix_host as mh
    try:
        if not heard.strip() or not (definition.get("matrix") or {}).get("home_room") or not mh.uses_matrix(definition):
            return False
        fast = app.get("fast_home")
        if fast is None:
            return False
        who = await asyncio.to_thread(voice_id.display_name, username) if username else ""
        await asyncio.sleep(UNBACKED_NOTE_AFTER_S)          # after the agent's own post of what it answered
        await asyncio.to_thread(fast.queue_post, agent, heard,
                                note or (claim_guard.retry_note if retried else claim_guard.chat_note)(said, family), who)
        return True
    except Exception as e:                       # never the speaker's problem
        logger.warning("voice: the answer that was not said was not noted in %s's chat (%s)", agent, type(e).__name__)
        return False


def _not_understood(fast: Any, agent: str, words: str, definition: Mapping[str, Any]) -> None:
    """Keep words that sounded like a light command and were not one, for Settings (never raises, never logs them)."""
    try:
        fast.not_understood(agent, words, definition)
    except Exception as e:
        logger.warning("voice: what was not understood was not kept (%s)", type(e).__name__)


async def _basics(app: Any, agent: str, definition: Mapping[str, Any], text: str, device: str, lang: str,
                  session_id: str) -> "Optional[Any]":
    """The time, the date, the volume, or a stop with nothing to stop (gateway/speaker_basics.py), done and answered
    as a ``timers_api.Result``; None when it is none of them (the agent answers). Never raises."""
    from gateway import fast_home_api, speaker_basics, timers_api
    try:
        try:
            names = [p["phrase"] for p in wake_host.phrases_of(agent, definition or {})]
        except Exception:
            names = []
        ask = speaker_basics.match(without_wake(text, agent, definition), names)
        if ask is None:
            return None
        if ask.kind == "stop":
            fast = app.get("fast_home")         # "never mind" to "Want me to remember …?": quick commands settle it
            ctx = fast_home_api.offer_context(agent, session_id=session_id)
            if fast is not None and ctx and getattr(fast, "offers", {}).get((agent, ctx)) is not None:
                return None
        handled, reply, intent = await asyncio.to_thread(speaker_basics.answer, ask, definition, device, lang)
        # 8 Dec (gateway/speaker_music.py): the speaker that heard it plays nothing itself, so "pause", "next", "stop"
        # are for the Spotify music a person of this household started on the household's music speaker, if any.
        # A "stop" in so many words: "never mind" and "cancel" end the turn and leave the music alone.
        said_stop = ask.kind != "stop" or re.search(r"\b(?:stop|arrete|arretez|pause)\b", timers_api.tm.normalise(text))
        if said_stop and intent in ("basic_stop", "basic_music_nothing", "basic_music_unknown"):
            from gateway import speaker_music
            links = app.get("agent_links")
            got = await speaker_music.instead_of_basic(app, getattr(links, "runtime", None), agent, definition,
                                                       "music_stop" if ask.kind == "stop" else ask.kind, lang)
            if got.handled:
                return timers_api.Result(True, got.reply, "basic_" + got.intent)
        # 10 Dec: "play", "more music", "carry on": Spotify music that is paused goes on; with none, it is a request
        # for music, matched further on (speaker_music.match), never the agent's guess.
        if intent == speaker_basics.MORE_ELSEWHERE:
            from gateway import speaker_music
            links = app.get("agent_links")
            got = await speaker_music.instead_of_basic(app, getattr(links, "runtime", None), agent, definition,
                                                       "music_resume", lang)
            if got.handled:
                return timers_api.Result(True, got.reply, "basic_" + got.intent)
    except Exception as e:
        logger.warning("voice: speaker basics failed (%s)", type(e).__name__)
        return None
    return timers_api.Result(True, reply, intent) if handled else None


async def _heard_row(text: str) -> "Optional[dict]":
    """Logos's speech-to-text row for these words (the one heard last when Home Assistant changed them), or None. Never
    raises."""
    try:
        row = voice_id.pick((await voice_id._stt("GET", f"/heard?key={voice_id.vp.heard_key(text)}")).get("heard") or [])
        if row is None:
            row = voice_id.recent_only((await voice_id._stt("GET", "/heard")).get("heard") or [])
        return row
    except Exception:
        return None


async def _front_chain(app: Any, agent: str, definition: Mapping[str, Any], words: str, device: str, who: str, lang: str,
                       session_id: str) -> "Optional[tuple]":
    """Offer ``words`` to the fixed handlers in the order a whole request meets them (the time and timers, the basics,
    routines, quick commands and lists, music): ``(kind, result)`` of the first that takes it and has done it, else None.
    Stretches for the front of a sentence (gateway/speaker_front.py) go through here; one nobody takes changes nothing."""
    from gateway import fast_home_api, routines_api, speaker_music, timers_api, understood_api
    meant = await understood_api.at_entry(app, agent, definition, words, f"speaker:{device}",
                                         fast_home_api.offer_context(agent, session_id=session_id))
    timed = await timers_api.at_speaker(app, agent, definition, meant, device, who, lang)
    if timed.handled:
        return "timer", timed
    basic = await _basics(app, agent, definition, meant, device, lang, session_id)
    if basic is not None:
        return "basic", basic
    auto = await routines_api.at_speaker(app, agent, definition, meant, device, who, lang)
    if auto.handled or auto.ask_agent:
        return "routine", auto
    quick = await fast_home_api.at_speaker(app, agent, definition, meant, device, who, lang, session_id)
    if quick.handled:
        return "quick", quick
    links = app.get("agent_links")
    tune = await speaker_music.at_speaker(app, links.runtime, agent, definition, meant, device, who, lang)
    if tune.handled:
        return "music", tune
    return None


async def handle_converse(request: "Any") -> "Any":
    from aiohttp import web
    from gateway import agent_chat, model_ready, request_record, speaker_ring

    if not authorised(request.headers.get("Authorization", "")):
        raise web.HTTPUnauthorized(text='{"error":"unauthorised"}', content_type="application/json")
    try:
        body = await request.json()
    except Exception:
        raise web.HTTPBadRequest(text='{"error":"json"}', content_type="application/json")
    text = str(body.get("text") or "").strip()[:MAX_TEXT]
    device = str(body.get("device_id") or body.get("satellite_id") or "speaker")
    if not text:
        raise web.HTTPBadRequest(text='{"error":"text is required"}', content_type="application/json")
    asked_at = time.time()
    links = request.app.get("agent_links")
    if text in (NOTHING_HEARD, UNCLEAR_HEARD):    # gateway/stt.py: no words; end the turn, close the mic
        chain = _chains.pop(device, None)
        woke = wake_host.agent_for(str(body.get("conversation_id") or ""))
        # "Stop" while a timer rings is a wake word of its own (gateway/timers_api.py): woken by it, the ringing stops.
        det = wake_host.last_detection(asked_at) if woke else None
        asked = _asked_last.get(device)
        if (text == UNCLEAR_HEARD and not det and asked is not None and _sorry_for.get(device) != asked
                and time.monotonic() - asked <= UNCLEAR_ANSWER_S):
            from gateway import speaker_music
            _sorry_for[device] = asked
            _chains[device] = (chain[0] if chain else 0, time.monotonic())
            speaker_music.still_asking(device)
            who_asked = woke or os.environ.get("LOGOS_VOICE_AGENT") or DEFAULT_AGENT
            lang = speaker_voice.answer_language(who_asked, "en")
            line = FRENCH.get(DID_NOT_CATCH, DID_NOT_CATCH) if lang == "fr" else DID_NOT_CATCH
            logger.info("voice: %s via %s: the answer to its question was speech with no words: said it did not "
                        "catch that, listening once more", who_asked, device[:12])
            return web.json_response({"speech": speaker_voice.said(request.app, who_asked, line),
                                      "conversation_id": str(body.get("conversation_id") or ""), "agent": who_asked,
                                      "continue": True})
        verdict = None
        if det and det.get("how") == wake_host.UNCONFIRMED:
            verdict = await wake_host.wait_verdict(det.get("wake", ""))
        if verdict is False:
            # Woken on a "maybe" its second check then turned down (7 Dec): a false wake, already counted as a "maybe".
            logger.info("voice: %s: woken on a near-miss of a name, not the name: nothing heard, nothing done", device[:12])
            return web.json_response({"speech": "", "conversation_id": str(body.get("conversation_id") or ""),
                                      "agent": "", "continue": False})
        if det and det.get("id") in wake_host.stop_ids():
            from gateway import timers_api
            stopped = timers_api.stop_at_speaker(request.app, device)
            logger.info("voice: %s via %s (the stop wake word)", stopped.intent, device[:12])
            return web.json_response({"speech": speaker_voice.said(request.app, woke, stopped.reply) if stopped.reply else "",
                                      "conversation_id": str(body.get("conversation_id") or ""), "agent": woke,
                                      "continue": False})
        # 7 Dec, speaker tests: the name for certain (the first spotter was sure, the second check said it was the
        # name, or the button), then no words. Kept as a request (before, none was), and the speaker says it did not
        # catch that when speech was heard. A near miss of a name with no verdict stays silent, as before.
        certain = bool(det) and (det.get("how") in ("spotter", "recheck", "button") or verdict is True)
        if certain and speaker_tests.on("name_stops_ring"):
            from gateway import timers_api           # the name over a ringing timer: stopped by the ringing loop
            svc = request.app.get("timers")
            if svc is not None and (svc.store.ringing(None) or getattr(svc, "word_stop_how", "") == "wake word"):
                stopped = timers_api.stop_at_speaker(request.app, device, how="wake word")
                if stopped.reply:
                    logger.info("voice: %s via %s (an agent's name over the ringing)", stopped.intent, device[:12])
                    return web.json_response({"speech": speaker_voice.said(request.app, woke, stopped.reply),
                                              "conversation_id": str(body.get("conversation_id") or ""), "agent": woke,
                                              "continue": False})
        if certain:
            sorry = text == UNCLEAR_HEARD and speaker_tests.on("unclear_sorry")
            lang = speaker_voice.answer_language(woke, "en")
            line = FRENCH.get(DID_NOT_CATCH, DID_NOT_CATCH) if lang == "fr" else DID_NOT_CATCH
            request_record.keep(request.app, request_record.speaker_record(
                agent=woke, device=device, at=asked_at, seconds=time.time() - asked_at,
                wake="button" if det.get("how") == "button" else "name", said=sorry,
                end=request_record.UNCLEAR if text == UNCLEAR_HEARD else request_record.NOTHING_SAID))
            if sorry:
                logger.info("voice: %s via %s: woken for certain, speech and no words: said it did not catch that",
                            woke, device[:12])
                _chains[device] = (0, time.monotonic())     # said again without the name: a follow-up, heard
                return web.json_response({"speech": speaker_voice.said(request.app, woke, line),
                                          "conversation_id": str(body.get("conversation_id") or ""), "agent": woke,
                                          "continue": True})
        # Woken, then nothing said: likely a false wake (counted for the wake words' tuning, gateway/wake_tune.py).
        if woke and wake_host.woken_since(asked_at):
            await asyncio.to_thread(voice_learn.wake_signals, NOTHING_HEARD, [], wake_host.last_detection(asked_at), False)
        return web.json_response({"speech": "", "conversation_id": str(body.get("conversation_id") or ""),
                                  "agent": "", "continue": False})

    # The agent whose name woke the speaker (VW.1), else the one this conversation started with.
    woken = wake_host.agent_for(str(body.get("conversation_id") or ""))
    agent = woken or os.environ.get("LOGOS_VOICE_AGENT") or DEFAULT_AGENT
    session_id = session_for(agent, device)
    turn_origin.register_run(agent, session_id, turn_origin.device_origin(device))     # the tickets' origin: the speaker (gateway/turn_origin.py)
    started = time.monotonic()
    # Follow-ups in a row on this speaker without its wake word: a fresh one starts over. Where the speaker wakes
    # to the agents' names, a turn without one is answered only as the follow-up the last answer asked for: soon
    # after it, and not past MAX_FOLLOWUPS. Anything else is speech the mic caught while Home Assistant kept
    # listening (1 Dec: after an empty hearing it listens again, and seven minutes on it heard the TV): no
    # answer, the mic closed, nothing posted.
    chains = _chains
    count, answered = chains.get(device, (0, -1e9))
    fresh = wake_host.woken_since(asked_at)
    followups = 0 if fresh else count + 1
    # The agent's question, for this turn only (whatever answers it, the next turn starts clean); none on a new wake.
    prev_q = _asked_back.pop(device, None)
    if fresh or answered < 0:
        prev_q = None
    detection = wake_host.last_detection(asked_at) if fresh else None
    runtime = getattr(links, "runtime", None)
    # Woken on a "maybe" (7 Dec, gateway/wake.py): the wake was sent at once so no word of the request was lost, and
    # the second check ran alongside. "Not the name": answered exactly like "[not for me]", the agent never asked.
    # No verdict within wake_host.CONFIRM_WAIT_S (it is nearly always there already): answered, as a confirmed wake.
    if detection and detection.get("how") == wake_host.UNCONFIRMED:
        confirmed = await wake_host.wait_verdict(detection.get("wake", ""))
        if confirmed is False:
            _chains.pop(device, None)
            logger.info("voice: %s via %s: woken on a near-miss of a name and the second check found no name: not "
                        "answered", agent, device[:12])
            request_record.keep(request.app, request_record.speaker_record(
                agent=agent, device=device, at=asked_at, seconds=time.time() - asked_at, end=request_record.NOT_THE_NAME,
                said=False))
            return web.json_response({"speech": "", "conversation_id": str(body.get("conversation_id") or ""),
                                      "agent": agent, "continue": False})
        detection["how"] = "recheck"        # as a wake the second check let through, for the turn's learning and records
    if not fresh and wake_host.in_use() and (started - answered > FOLLOW_WINDOW_S or followups > MAX_FOLLOWUPS):
        logger.info("voice: %s: speech without the wake word %.0fs after the last answer: not answered", device[:12],
                    started - answered)
        # Home Assistant woke the speaker by itself: if these words start with an agent's name, ours missed it.
        await _wake_signals(runtime, text, None, False)
        request_record.keep(request.app, request_record.speaker_record(
            agent=agent, device=device, at=asked_at, seconds=time.time() - asked_at, end="no_wake_word", said=False))
        return web.json_response({"speech": "", "conversation_id": str(body.get("conversation_id") or ""),
                                  "agent": agent, "continue": False})

    failed_before = _failed.pop(device, None)        # the last that went wrong here, for learning from a retry (7 Dec)
    stats: Stats = request.app["voice_stats"]
    measured: dict = {}
    learn: dict = {"who": None, "done": False}       # for gateway/voice_learn.py, after the turn
    ringx: dict = {}                                 # for the speaker's LED ring: "colour", "guest" (gateway/speaker_ring.py)
    # A routine whose last step asks the agent (6 Dec, gateway/routines_api.py): the request, what Logos already
    # answered for its other steps, and the note that tells the agent what this is.
    routine: dict = {"ask": "", "said": "", "note": ""}

    def learned(outcome: str, said: str, intent: str = "") -> None:
        if learn["done"]:
            return
        learn["done"] = True
        voice_learn.note_turn(request.app, device=device, text=text, agent=agent, who=learn["who"],
                              wake=(detection or {}).get("how", "name").replace("spotter", "name") if fresh else "followup",
                              outcome=outcome, answer=said, intent=intent)
        asyncio.ensure_future(_wake_signals(runtime, text, detection, not fresh, said))

    heard = speech_lang.detect(text)           # V3.4: Home Assistant's "language" is the pipeline's
    lang = speaker_voice.answer_language(agent, heard)       # a language switched off: the agent's main one

    # End-to-end timing (3 Dec; gateway/voice_timing.py): numbers only, one record per turn.
    timing: dict = {"heard": None, "thinking": False, "stream": False, "filler": False, "first_at": None}
    # What handled this request and how it ended (6 Dec; gateway/request_record.py): fixed words and numbers only.
    # ``tried``: the fixed handlers looked at so far; ``handed``: the agent was given the words; ``seens``: the tool
    # calls of each pass of its turn (counted, never named).
    rr: dict = {"tried": [], "reason": "", "model": "", "handed": False, "seens": [], "sounded": False,
                "logos_first": False, "second": "", "second_s": None, "front": None, "tv_told": False}

    def wake_kind() -> str:
        if fresh:
            if (detection or {}).get("id") in wake_host.stop_ids():
                return "stop_word"
            return "button" if (detection or {}).get("how") == "button" else "name"
        return "follow_up" if wake_host.in_use() else "other"       # other: Home Assistant woke the speaker itself

    def request_recorded(path: str, outcome: str, handler: str, asked: bool, said: bool, how: str = "") -> None:
        try:
            end = ("logos" if handler else "refused" if path == "refused" else "not_for_me" if outcome == "not_for_me"
                   else path if path in ("off", "down") else outcome)
            request_record.keep(request.app, request_record.speaker_record(
                agent=agent, device=device, at=asked_at, seconds=time.time() - asked_at, wake=wake_kind(),
                speech_s=(timing["heard"] or {}).get("speech") if isinstance(timing["heard"], Mapping) else None,
                listening=timing["heard"],          # how long was listened to, and what was dropped from the end
                tried=rr["tried"], handler=handler, asked=asked, sounded=rr["sounded"], end=end, reason=rr["reason"],
                model=rr["model"], filler=timing["filler"], tools=sum(s.calls for s in rr["seens"]), said=said,
                logos_first=rr["logos_first"], handed=rr["handed"], how=how, second_try=rr["second"],
                second_s=rr["second_s"], front=rr["front"], tv_told=rr["tv_told"]))
        except Exception as e:                      # never the speaker's problem
            logger.info("request record: not kept (%s)", type(e).__name__)

    def record(path: str, outcome: str, handler: str = "", asked: bool = False, said: bool = True, how: str = "") -> None:
        request_recorded(path, outcome, handler, asked, said, how)
        try:
            from gateway import voice_timing
            store = request.app.get("voice_timings")
            if store is None:
                return
            rec = store.add({"path": path, "agent": agent, "outcome": outcome, "thinking": timing["thinking"],
                             **({"retried": True} if timing.get("retried") else {}),
                             **({"short": True} if timing.get("short") else {}),
                             **({"handed_over": True} if timing.get("handed_over") else {}), "stream": timing["stream"], "filler": timing["filler"],
                             **({"second_s": rr["second_s"]} if rr["second_s"] is not None else {}),
                             **voice_timing.stages(asked_at, timing["first_at"], time.time(),
                                                   (detection or {}).get("heard_at"), timing["heard"])})
            logger.info("voice timing: %s", voice_timing.log_line(rec))
        except Exception as e:                      # never the speaker's problem
            logger.info("voice timing: not kept (%s)", type(e).__name__)

    def finish(outcome: str, words: str, path: str = "model", held: bool = False) -> dict:
        """The reply for Home Assistant: {"speech", "conversation_id", "agent", "continue"}. ``held``: the turn
        used a private tool while private details may not be said (D2, gateway/speaker_privacy.py)."""
        if outcome == "ok" and speaker_gate.is_token(words):
            chains.pop(device, None)                # not said to it: silence, the mic closed
            _asked_last.pop(device, None)
            logger.info("voice: %s via %s: not meant for it, not answered", agent, device[:12])
            # Nothing is kept: not note_turn (its clip of the voice, the words), only the wake word's own count.
            learn["done"] = True
            asyncio.ensure_future(_wake_signals(runtime, text, detection, not fresh, NOT_FOR_ME))
            record(path, "not_for_me", said=False)
            return {"speech": "", "conversation_id": session_id, "agent": agent, "continue": False}
        if outcome == "ok" and handed_over(words):
            outcome, words = "failed", FAILED                # the hand-over could not be made: never said as it is
        if outcome == "ok" and held:
            # Not spoken: a fixed line; the whole answer is in the agent's chat (logos-speaker-chat). Never logged.
            outcome = speaker_privacy.OUTCOME
            known = learn["who"] is not None and getattr(learn["who"], "known", False)
            said = speaker_privacy.held_line(lang, known, definition,
                                             own_chat=known and _own_chat(request.app, agent, learn["who"].username))
        else:
            said = ""
        said = said or spoken(presence.spoken_part(words)) or (
            ONLY_IN_CHAT if outcome == "ok" and str(words or "").strip() and speaker_tests.on("details_in_chat")
            else FAILED)
        offered = request.app["voice_offered"]                     # session -> when it last offered more help
        if outcome == speaker_privacy.OUTCOME:
            pass
        elif has_offer(said) and fast_home.homeish(text):
            said = drop_offers(said)                                # a lights command is one-time: no offer (1 Dec)
        elif has_offer(said):
            if time.monotonic() - offered.get(session_id, -OFFER_GAP_S * 2) < OFFER_GAP_S:
                said = drop_offers(said)                            # offered already in this conversation
            else:
                offered[session_id] = time.monotonic()
        if lang == "fr" and outcome != speaker_privacy.OUTCOME:
            said = FRENCH.get(said, said)
        if routine["said"]:                                       # a routine's steps Logos did, before the agent's part
            said = f"{routine['said']} {said}"
        # Read out in this agent's voice (V1.2), marked for Home Assistant's phrase cache (V3.3).
        speech = speaker_voice.said(request.app, agent, said)
        if measured:
            stats.observe(agent, measured["model"], measured["turn"], outcome, time.monotonic() - started)
        logger.info("voice: %s via %s: %s in %.1fs (%s)", agent, device[:12], outcome, time.monotonic() - started, lang)
        chains[device] = (followups, time.monotonic())          # when this answer was given: the follow-up window
        if said.rstrip().rstrip('"\'”’)').endswith("?"):
            _asked_last[device] = time.monotonic()
        else:
            _asked_last.pop(device, None)
        learned(outcome, said)
        record(path, outcome, said=bool(speech))
        went_wrong(outcome)
        # The honest line asks about Logos's best guess (7 Dec, firm_second_try): its yes or no is heard too.
        return {"speech": speech, "said": said, "conversation_id": session_id, "agent": agent,
                "continue": outcome in ("ok", misheard.OUTCOME) and keep_listening(text, said, followups), **ringx}

    def went_wrong(outcome: str) -> None:
        """Speaker test learn_from_retries (7 Dec): Logos did not do it and the agent made no house call that worked:
        kept for this speaker, in case it is said again in words Logos does at once. Never a refusal, a turn not meant
        for it, words that were not heard, or a routine's last step."""
        if outcome in ("not_for_me", "refused") or routine["ask"] or text in (NOTHING_HEARD, UNCLEAR_HEARD):
            return
        if any(s.families & HOUSE_FAMILIES for s in rr["seens"]):
            return
        try:
            words = without_wake(text, agent, definition)
        except NameError:                            # answered before the agent's definition was read
            words = text
        _failed[device] = (time.monotonic(), agent, words)

    def answer(outcome: str, words: str, path: str = "model", held: bool = False) -> "web.Response":
        out = finish(outcome, words, path, held)
        out.pop("said", None)
        return web.json_response(out)

    from gateway import timers_api

    def timer_answer(got: "timers_api.Result") -> "web.Response":
        took = time.monotonic() - started
        stats.observe(agent, "quick-command", "fast", "ok", took)
        logger.info("voice: %s by %s via %s in %.2fs", got.intent, agent, device[:12], took)
        learned("ok", got.reply, got.intent)
        basic_one = str(got.intent or "").startswith("basic_")
        record("basic" if basic_one else "timer", "ok", handler="basic" if basic_one else "timer", asked=got.ask,
               said=bool(got.reply))
        if got.ask:
            chains[device] = (followups, time.monotonic())     # "The pasta one or the eggs one?": the answer is heard
            _asked_last[device] = time.monotonic()
        else:
            _asked_last.pop(device, None)
        return web.json_response({"speech": speaker_voice.said(request.app, agent, got.reply) if got.reply else "",
                                  "conversation_id": session_id, "agent": agent, "continue": got.ask, **ringx})

    # A timer ringing: "stop", "OK", "thanks" stop it at once, before anything else (2 Dec). Woken by the stop
    # word itself (a wake word only while one rings): that stopped it already, whatever was said after (3 Dec).
    timers_svc = request.app.get("timers")
    rr["tried"].append("timer")
    det = wake_host.last_detection(asked_at) if fresh else None
    if det and det.get("id") in wake_host.stop_ids():
        return timer_answer(timers_api.stop_at_speaker(request.app, device))
    if timers_svc is not None and timers_svc.store.ringing(None):
        try:                                                    # "Hey Home, stop": the words after the name
            spoken_def = await asyncio.to_thread(links.runtime.load, agent) if links else {}
        except Exception:
            spoken_def = {}
        words = without_wake(text, agent, spoken_def)
        try:
            names = [p["phrase"] for p in wake_host.phrases_of(agent, spoken_def or {})]
        except Exception:
            names = []
        if timers_api.tm.stops_ringing(words, names) or timers_api.tm.stops_ringing(text, names):
            return timer_answer(timers_api.stop_at_speaker(request.app, device, how="words"))
        if fresh and speaker_tests.on("name_stops_ring"):
            # 7 Dec, speaker test: the name over the ringing stops it (the ringing loop nearly always has already);
            # what was said after it is then answered as usual.
            timers_api.stop_by_word(request.app, "wake word")
    if fresh and timers_svc is not None and getattr(timers_svc, "word_stop_how", "") == "wake word":
        # 9 Dec: "Alexa, stop the timer" over a ringing one. The name had already stopped the ringing, so nothing
        # rang any more when the words came, and they were answered "there is no timer to stop". Words that ask to
        # stop, just after the name stopped one, are that stop: "Timer stopped."
        kept = getattr(timers_svc, "word_stop", None)
        if kept and timers_svc.clock() - kept[0] <= timers_api.WORD_STOP_SAY_S and not timers_svc.store.ringing(None):
            try:
                said = without_wake(text, agent, await asyncio.to_thread(links.runtime.load, agent) if links else {})
            except Exception:
                said = text
            cmd = timers_api.tm.parse(said) or timers_api.tm.parse(text)
            if (timers_api.tm.stops_ringing(said) or timers_api.tm.stops_ringing(text) or timers_api.tm.is_stop(said)[0]
                    or (cmd is not None and cmd.action == "cancel" and not cmd.label)):
                return timer_answer(timers_api.stop_at_speaker(request.app, device, how="words"))
        timers_svc.word_stop = None                 # words followed the name: "Timer stopped." is not said for it

    links = request.app.get("agent_links")
    if links is None:
        return answer("down", DOWN, "down")
    try:
        definition = await asyncio.to_thread(links.runtime.load, agent)
    except Exception as e:  # unknown agent
        logger.warning("voice: %s unreachable: %s", agent, e)
        return answer("down", DOWN, "down")

    # VO.2: who is speaking, from their voice (gateway/voice_id.py). A personal agent answers only its people.
    ring_for: dict = {}

    async def ring_fields() -> None:
        ring_for["who"] = who
        try:
            ringx.update(await asyncio.to_thread(speaker_ring.converse_fields, request.app, agent, who))
        except Exception as e:                       # never the speaker's problem
            logger.info("voice: ring colour not read (%s)", type(e).__name__)

    who = await voice_id.identify(request.app, text)
    await ring_fields()
    timing["heard"] = getattr(who, "heard", None) if who is not None else None    # Logos's speech to text: its times
    # Timers (2 Dec; gateway/timers_api.py): "set a pasta timer for 8 minutes", "how long left?", "cancel the
    # timer" are done at once, without the agent, for anyone at the speaker (a guest cooking too). Before the voice
    # checks: a timer is nobody's private business. "The pasta one or the eggs one?" listens for the answer.
    # 7 Dec: the household's own wordings ("countdown {time}", Routines › Ready-made; gateway/understood_api.py): the
    # words without the wake word become their meaning once, here, so every branch below sees the same words. Not
    # while a question waits for its answer on this speaker. What the agent is handed, if it comes to that, is as said.
    # 7 Dec, speaker test fillers_silent: "Um." alone after the name is not a request: no answer, the mic closed.
    # Never when the last answer on this speaker asked something (a follow-up may be "Okay.").
    if fresh and speaker_tests.on("fillers_silent") and filler_only(without_wake(text, agent, definition)) \
            and time.monotonic() - _asked_last.get(device, -1e9) > ASKED_WINDOW_S:
        chains.pop(device, None)
        logger.info("voice: %s via %s: one filler word after the name: not answered", agent, device[:12])
        request_record.keep(request.app, request_record.speaker_record(
            agent=agent, device=device, at=asked_at, seconds=time.time() - asked_at, wake=wake_kind(),
            end=request_record.FILLER, said=False))
        return web.json_response({"speech": "", "conversation_id": session_id, "agent": agent, "continue": False})
    from gateway import fast_home_api, understood_api
    meant = await understood_api.at_entry(request.app, agent, definition, without_wake(text, agent, definition),
                                         f"speaker:{device}", fast_home_api.offer_context(agent, session_id=session_id))
    timed = await timers_api.at_speaker(request.app, agent, definition, meant, device,
                                        who.username if who is not None and who.known else "", lang)
    if timed.handled:
        return timer_answer(timed)
    # The time, the date, the speaker's volume, and "stop"/"never mind" with nothing to stop (3 Dec;
    # gateway/speaker_basics.py): what Home Assistant's local intents answered at once, answered here, for anyone.
    rr["tried"].append("basic")
    basic = await _basics(request.app, agent, definition, meant, device, lang, session_id)
    if basic is not None:
        stats.basics[basic.intent] = stats.basics.get(basic.intent, 0) + 1
        logger.info("voice: %s (%d since start)", basic.intent, stats.basics[basic.intent])
        if basic.intent == "basic_stop":
            chains.pop(device, None)                    # nothing to stop: the conversation is over
        return timer_answer(basic)
    # Settings › Permissions (4 Dec): "Answers at the speaker" at No access. Its names no longer wake the speaker
    # (gateway/wake_host.py answering); reached another way, it answers nothing and does nothing: no quick command,
    # no words to the agent, nothing posted. Timers, the time and the volume above are Logos's own, for anyone.
    from gateway import permission_table
    if permission_table.speaker_off(os.environ, agent, "answers"):
        logger.info("voice: %s via %s: turned off at the speaker in Permissions, not answered", agent, device[:12])
        rr["reason"] = "permission_off"
        return answer("refused", TURNED_OFF.get(lang, TURNED_OFF["en"]), "refused")
    # Words that claim to be someone whose voice this clearly is not (gateway/impostor.py, 27 Nov).
    suspect, extra = await check_claim(request.app, session_id, text, who, agent, definition)
    # VO.3: learn from it afterwards (labelled when its person's agent's name woke the speaker). Never waited for.
    if who is not None and who.heard:
        claim = impostor.claimed(text, await asyncio.to_thread(_people)) or impostor.suspect_for(request.app, session_id)
        named = bool(woken) and (detection or {}).get("how") != "button"     # a held button names nobody's voice
        asyncio.ensure_future(voice_id.collect(request.app, who, definition, named, claim))
    if suspect:
        if who is not None and who.username == suspect:      # a borderline match does not count now
            who = voice_id.Who(voice_id.vp.UNSURE, enrolled=who.enrolled, active=who.active)
        owners = voice_id._owners(definition)
        if owners is not None and definition.get("role") != "household" and suspect in owners:
            return answer("refused", impostor.refusal(voice_id.display_name(suspect)), "refused")
    learn["who"] = who
    if who is not ring_for.get("who"):               # the check of a claimed name changed it
        ringx.clear()
        await ring_fields()
    refused = voice_id.refusal(definition, who)
    if refused and "household agent can help" in refused:     # pointed to the household agent: by its name, read now
        # Its display name (as renamed in Agents › Settings), not its wake name, which a rename may leave as it was.
        home = await asyncio.to_thread(voice_id.household_name, links.runtime, False)
        refused = voice_id.refusal(definition, who, home)
    if refused:
        return answer("refused", refused, "refused")

    # 7 Dec, speaker test firm_second_try: the yes or no to Logos's own "Did you mean the balcony light?" (said when
    # the agent did nothing). A yes does that guess at once, as a quick command; a no ends it; anything else goes on.
    guessed = _guessed.pop(device, None)
    if guessed and guessed[1] == agent and time.monotonic() - guessed[0] <= GUESS_WINDOW_S:
        from gateway import fast_home_api
        reply = fast_home.answer_to_offer(meant)
        if reply == "yes":
            got = await fast_home_api.at_speaker(request.app, agent, definition, guessed[2].command, device,
                                                 who.username if who is not None and who.known else "", lang, session_id)
            logger.info("voice: %s via %s: yes to Logos's guess: %s", agent, device[:12],
                        "done" if got.handled else "not done")
            if not got.handled:
                return answer(misheard.OUTCOME, misheard.honest(lang))
            learned("ok", got.reply, got.intent)
            record("quick", "ok", handler=request_record.handler_of(got.intent), said=bool(got.reply), how=got.how)
            return web.json_response({"speech": speaker_voice.said(request.app, agent, got.reply),
                                      "conversation_id": session_id, "agent": agent, "continue": False})
        if reply == "no":
            line = "D'accord." if lang == "fr" else "Okay."
            _asked_last.pop(device, None)
            record("quick", "ok", handler="quick_command", said=True)
            return web.json_response({"speech": speaker_voice.said(request.app, agent, line),
                                      "conversation_id": session_id, "agent": agent, "continue": False})

    # Routines (6 Dec; gateway/routines_api.py): a request that is exactly one of this agent's phrases ("it's
    # tea time") starts its steps at once, without the agent. After the voice checks (it is said to this agent), and
    # before the quick commands: a phrase that is both starts the routine.
    from gateway import routines_api
    rr["tried"].append("routine")
    auto = await routines_api.at_speaker(request.app, agent, definition, meant,
                                            device, who.username if who is not None and who.known else "", lang)
    if auto.ask_agent:
        # Its last step is the agent's ("ask_agent"): the turn goes on below exactly as any spoken request does, with
        # the step's fixed request in place of the phrase. What Logos already did and answered is said first.
        routine.update(ask=auto.ask_agent, said=auto.reply, note=auto.handover)
        rr["logos_first"] = True
        logger.info("voice: routine by %s via %s: its last step goes to the agent", agent, device[:12])
    if auto.handled:
        took = time.monotonic() - started
        stats.observe(agent, "quick-command", "fast", "ok", took)
        logger.info("voice: routine by %s via %s in %.2fs", agent, device[:12], took)
        learned("ok", auto.reply, auto.intent)
        record("quick", "ok", handler="routine", said=bool(auto.reply))
        return web.json_response({"speech": speaker_voice.said(request.app, agent, auto.reply),
                                  "conversation_id": session_id, "agent": agent, "continue": False})
    # Quick commands (1 Dec; gateway/fast_home_api.py): "kitchen lights off" is done at once, without the
    # agent (which need not even be running), answered in a few words, and the conversation closes: a one-time
    # command. "Undo" / "no, the lounge" within two minutes puts it back. A yes or no to "Want me to remember …?"
    # (asked at the end of the agent's last answer in this session) is answered here too. Anything else goes on.
    from gateway import fast_home_api
    if not routine["ask"]:
        rr["tried"] += ["list", "quick_command", "scene"]
    quick = fast_home_api.Result() if routine["ask"] else await fast_home_api.at_speaker(
        request.app, agent, definition, meant,
        device, who.username if who is not None and who.known else "", lang, session_id)
    if quick.handled:
        took = time.monotonic() - started
        stats.observe(agent, "quick-command", "fast", "ok", took)
        logger.info("voice: fast-home %s by %s via %s in %.2fs", quick.intent, agent, device[:12], took)
        learned("ok", quick.reply, quick.intent)
        record("quick", "ok", handler=request_record.handler_of(quick.intent), asked=quick.ask, said=bool(quick.reply),
               how=quick.how)
        # Said again after it went wrong (7 Dec, speaker test learn_from_retries): the words that failed become another
        # wording of what was just done, when FastHome.learn_from_retry finds it safe. A file write; no house call.
        if failed_before and failed_before[1] == agent and quick.intent in ("on", "off", "brightness", "scene") \
                and not quick.ask and time.monotonic() - failed_before[0] <= RETRY_LEARN_S:
            fast = request.app.get("fast_home")
            if fast is not None:
                await asyncio.to_thread(fast.learn_from_retry, agent, failed_before[2], f"speaker:{device}", definition)
        if quick.ask:                                   # "Which room: …?" / "Which list: …?": the answer is heard
            chains[device] = (followups, time.monotonic())
        return web.json_response({"speech": speaker_voice.said(request.app, agent, quick.reply),
                                  "conversation_id": session_id, "agent": agent, "continue": quick.ask})
    # Music (8 Dec; gateway/speaker_music.py): "play some jazz", "play my playlist Sunday on Béla's Spotify" start
    # on the household's music speaker from the speaker's own Spotify (their voice, or the name said; "Whose
    # Spotify?" is asked when neither tells), without the agent. After the quick commands: "put on the lamp" is theirs.
    if not routine["ask"]:
        from gateway import speaker_music
        tune = await speaker_music.at_speaker(request.app, links.runtime, agent, definition, meant, device,
                                              who.username if who is not None and who.known else "", lang)
        if tune.handled:
            took = time.monotonic() - started
            stats.observe(agent, "quick-command", "fast", "ok", took)
            logger.info("voice: %s by %s via %s in %.2fs", tune.intent, agent, device[:12], took)
            learned("ok", tune.reply, tune.intent)
            record("quick", "ok", handler="quick_command", asked=tune.ask, said=bool(tune.reply))
            if tune.ask:                                # "Whose Spotify: Gary's or Béla's?": the answer is heard
                chains[device] = (followups, time.monotonic())
                _asked_last[device] = time.monotonic()
            return web.json_response({"speech": speaker_voice.said(request.app, agent, tune.reply) if tune.reply else "",
                                      "conversation_id": session_id, "agent": agent, "continue": tune.ask})
    # 16 Dec: whether the speaker's TV is on, read once for the turn (read only; cached; unknown is off).
    tv_state: dict = {}

    async def tv_now() -> bool:
        if "on" not in tv_state:
            tv_state["on"] = await speaker_tv.is_on_async(device)
        return tv_state["on"]

    async def front_try() -> "Optional[web.Response]":
        """16 Dec, speaker test tv_front_command (gateway/speaker_front.py): with the TV on and nothing fixed taking the
        whole sentence, a command at the front that the sound also shows ending there is done and the rest is taken for
        the TV. The same handlers, in the same order, are offered each stretch; one that is not taken changes nothing.
        None: nothing was done and the request goes on as before."""
        words = text.split()
        whole = without_wake(text, agent, definition)
        lead = max(0, len(words) - len(whole.split())) if whole != text and text.endswith(whole) else 0
        if len(words) - lead < 2 or not await tv_now():
            return None
        row = who.heard if who is not None and who.heard else await _heard_row(text)
        if timing["heard"] is None and isinstance(row, Mapping):
            timing["heard"] = row
        stretches = speaker_front.plan(words, lead, row)
        rr["front"] = 0                                  # looked at, so far refused
        who_name = who.username if who is not None and who.known else ""
        for st in stretches:
            said = " ".join(words[lead:st.end])
            got = await _front_chain(request.app, agent, definition, said, device, who_name, lang, session_id)
            if got is None:
                continue
            kind, res = got
            rr["front"] = len(words) - st.end
            logger.info("voice: %s via %s: a command at the front of the sentence (%s, %d words dropped, by %s)", agent,
                        device[:12], kind, rr["front"], st.how)
            if kind in ("timer", "basic"):
                return timer_answer(res)
            if kind == "routine":
                if res.ask_agent:                        # its last step is the agent's: the turn goes on as a routine's
                    routine.update(ask=res.ask_agent, said=res.reply, note=res.handover)
                    rr["logos_first"] = True
                    return None
                record("quick", "ok", handler="routine", said=bool(res.reply))
                return web.json_response({"speech": speaker_voice.said(request.app, agent, res.reply),
                                          "conversation_id": session_id, "agent": agent, "continue": False})
            stats.observe(agent, "quick-command", "fast", "ok", time.monotonic() - started)
            asked = bool(getattr(res, "ask", False))
            if kind == "quick":
                record("quick", "ok", handler=request_record.handler_of(res.intent), asked=asked, said=bool(res.reply),
                       how=res.how)
            else:
                record("quick", "ok", handler="quick_command", asked=asked, said=bool(res.reply))
            if asked:
                chains[device] = (followups, time.monotonic())
                if kind == "music":
                    _asked_last[device] = time.monotonic()
            return web.json_response({"speech": speaker_voice.said(request.app, agent, res.reply) if res.reply else "",
                                      "conversation_id": session_id, "agent": agent, "continue": asked})
        return None

    if not routine["ask"] and speaker_tests.on("tv_front_command"):
        try:
            front = await front_try()
        except Exception as e:                           # never the speaker's problem: the request goes on as before
            logger.warning("voice: a command at the front failed (%s)", type(e).__name__)
            front = None
        if front is not None:
            return front
    # 16 Dec, speaker test ignore_overheard (gateway/speaker_gate.py): what Logos did not do itself, and is too long to be
    # a request (more so with the TV on), is not for the agent: nothing said, posted or kept, not even in "not understood".
    if not routine["ask"] and speaker_tests.on("ignore_overheard") and await speaker_gate.too_long(
            speaker_gate.count(without_wake(text, agent, definition)), bool(who is not None and who.known), device):
        chains.pop(device, None)
        _asked_last.pop(device, None)
        logger.info("voice: %s via %s: %d words, too long for a request: not answered, nothing kept", agent, device[:12],
                    speaker_gate.count(without_wake(text, agent, definition)))
        request_record.keep(request.app, request_record.speaker_record(
            agent=agent, device=device, at=asked_at, seconds=time.time() - asked_at, wake=wake_kind(), tried=rr["tried"],
            end=request_record.TOO_LONG, said=False))
        return web.json_response({"speech": "", "conversation_id": session_id, "agent": agent, "continue": False})
    # Why it was not a quick command, for the log (never the words): it may have sounded like one and not been matched.
    # Counted too (/metrics), to see which kinds are worth adding as quick commands (3 Dec).
    if fast_home.homeish(text) and not routine["ask"]:
        rr["sounded"] = True
        stats.missed[agent] = stats.missed.get(agent, 0) + 1
        # "timer words": it also mentioned a timer or an alarm and the timers did not take it either (3 Dec: one such
        # turn of 13 words could not be told apart from a lights one).
        logger.info("voice: not a quick command though it sounded like one (%s, %s words, name %s, timer words %s; "
                    "%d since start)", agent, len(text.split()),
                    "taken off" if without_wake(text, agent, definition) != text else "not found",
                    "yes" if timers_api.tm.timerish(text) else "no", stats.missed[agent])
        # Heard but not understood (3 Dec; Routines › Ready-made › Not understood since 7 Dec): the words, kept in the household's own
        # library file only, to be made a phrase of a command in one tap. Never waited for.
        fast = request.app.get("fast_home")
        if fast is not None:
            asyncio.ensure_future(asyncio.to_thread(_not_understood, fast, agent, without_wake(text, agent, definition),
                                                    definition))

    def quiet_no(why: str) -> "web.Response":
        """The model cannot answer (off, a game, a model test): the speaker says nothing and stops listening. ``ring``
        is the cue for its lights (the integration flashes the ring once it knows the field; older ones ignore it)."""
        chains.pop(device, None)
        _asked_last.pop(device, None)
        logger.info("voice: %s via %s: the model cannot answer (%s): nothing said", agent, device[:12], rr["reason"])
        learned(why, "")
        record(why, why, said=False)
        went_wrong(why)
        return web.json_response({"speech": "", "conversation_id": session_id, "agent": agent, "continue": False,
                                  "ring": RING_CANNOT, **ringx})

    def not_done(why: str, reason: str = "") -> "web.Response":
        # The agent never got the words: Logos puts them in its chat, so the request is not lost (3 Dec). Not
        # answered later: a line in the chat says it was not done, and why. ``reason``: why the model cannot
        # answer, as gateway/model_ready.py knows it (a game, or plainly off).
        rr["reason"] = "agent_down" if why == "down" else (reason or model_ready.OFF)
        if why == "off":
            rr["model"] = "off"
        heard_words = without_wake(text, agent, definition)
        note_why = "game" if rr["reason"] == model_ready.GAME else "testing" if rr["reason"] == model_ready.TESTING else why
        asker = who.username if who is not None and who.known else ""
        asyncio.ensure_future(post_not_done(request.app, links.runtime, agent, definition, heard_words, note_why, asker))
        if why != "down":
            return quiet_no(why)
        return answer(why, DOWN, why)

    try:
        await links.health(agent)
        client = await links.client(agent)
    except Exception as e:  # not running, sandbox unreachable
        logger.warning("voice: %s unreachable: %s", agent, e)
        return not_done("down")

    # Can the model answer at all? Asked first, cheaply (6 Dec; gateway/model_ready.py: the model guard's own
    # state and the AI computer's watcher, reused for a few seconds, a tenth of a second at most): when it is off, or
    # busy with a game, the person hears so at once, with that reason, instead of waiting for a load that will not
    # come. Not known is not "off": the turn goes on as before.
    try:
        backup = await asyncio.to_thread(agent_chat.has_backup, definition)
    except Exception:
        backup = False
    ready = await model_ready.check(request.app, links.runtime, definition, backup)
    if ready["on"] is False:
        logger.info("voice: %s via %s: not handed over, the model cannot answer (%s)", agent, device[:12], ready["reason"])
        return not_done("off", ready["reason"])
    # A local model that was unloaded is loaded first, as for the web chat.
    woken_up = False
    try:
        async for payload in agent_chat.wake_model(
                definition.get("model") or {}, links.runtime.runner.http, backup=backup):
            if payload.get("error_type") == agent_chat.MODEL_OFF:
                return not_done("off", model_ready.why_off(request.app))
        woken_up = True
    except Exception as e:
        logger.warning("voice: waking the model failed: %s", e)
    rr["handed"] = True
    rr["model"] = "on" if ready["on"] or (woken_up and model_ready.local_only(definition, backup)) else "unknown"

    timing["thinking"] = thinks(definition, routine["ask"] or text)   # the agent's setting, or the person asked
    timing["stream"] = bool(body.get("stream")) and streaming_on()     # the integration takes pieces, and it is on
    measured.update(model=model_of(definition),
                    turn="first" if await is_first(client, session_id) else "followup")
    # D2: private details out loud only while the speaker's own phone is home (gateway/presence.py).
    private_ok = await presence.at_home(who.username if who is not None and who.known else None)
    if private_ok and permission_table.speaker_off(os.environ, agent, "private"):
        private_ok = False        # "Says private things aloud" at No access (Settings › Permissions): never, home or not
    tv_rule = ""
    if speaker_tests.on("tv_tell_agent") and await tv_now():
        tv_rule, rr["tv_told"] = TV_ON_RULE, True
    instructions = " ".join(p for p in (voice_id.instructions(INSTRUCTIONS, who), voice_id.learning_line(definition, who),
                                        presence.rule(private_ok), extra, MAYBE_NOT_FOR_YOU if followups else NOT_FOR_ME_RULE if speaker_tests.on("ignore_overheard") else "", tv_rule,
                                        THINK_RULE if timing["thinking"] else SHORT_RULE, language_rule(heard, lang),
                                        quick.handover, routine["note"]) if p)
    # A short prompt and the speaker's tools only, when the words are about what those tools do (5 Dec, above).
    full_instructions = instructions
    timing["short"] = short_mode(routine["ask"] or text, timing["thinking"])
    plain_words = routine["ask"] or without_wake(text, agent, definition)
    if (timing["short"] and speaker_tests.on("brain_topics_full") and not misheard.command_like(plain_words)
            and names_topic(plain_words, await topic_words_for(request.app, agent))):
        timing["short"] = False                            # it names a page of the agent's brain (22 Dec)
        logger.info("voice: %s via %s: the request names a page of the brain (%d characters heard): every tool",
                    agent, device[:12], len(text))
    if timing["short"]:
        instructions = f"{short_head(definition, agent)} {instructions}"
    asked = voice_id.tagged(routine["ask"] or without_wake(text, agent, definition), who)
    # D2 enforced (3 Dec, gateway/speaker_privacy.py): a turn that used a private tool while private details may not
    # be said is not spoken, whatever the model wrote; the instruction above stays too.
    watch = speaker_privacy.Watch(definition, private_ok)
    # Whose request it is, when the voice is recognised for certain: a private one goes to their own chat with Home (4 Dec).
    watch.who = who.username if who is not None and who.known else ""
    speaker_privacy.TURNS.start(agent, session_id, watch)       # the plugin's chat post asks it: held → it alerts
    # The speaker never says a house action happened when the turn sent nothing (4 Dec, gateway/claim_guard.py).
    from gateway import claim_guard

    request_words = routine["ask"] or without_wake(text, agent, definition)
    # 7 Dec, speaker tests misheard_context and firm_second_try (gateway/misheard.py): the house's names and Logos's
    # closest guesses, read once for the turn (a second at most; none when the house cannot be read). The note goes at
    # the end of the person's turn, never in the instructions, so the system prompt stays the same turn after turn.
    misheard_on, firm_on = speaker_tests.on("misheard_context"), speaker_tests.on("firm_second_try")
    spoke = "fr" if heard == "fr" else "en"          # the request's own language (the answer's may differ)
    ctx = await misheard.context(request.app, agent, definition, request_words) \
        if (misheard_on or firm_on) and not routine["ask"] else misheard.Context()
    if misheard_on and not routine["ask"]:
        asked = misheard.with_note(asked, misheard.note(spoke, ctx, families_offered(definition)))

    def new_seen() -> "claim_guard.Seen":
        rr["seens"].append(claim_guard.Seen())          # each pass's tool calls, counted for the request's record
        rr["seens"][-1].asked = request_words
        return rr["seens"][-1]

    seen = new_seen()
    # A timer the agent sets in this turn is one set at this speaker (gateway/timers_api.py speaking).
    timers_api.speaking(agent, device, words=request_words)

    async def backed(outcome: str, words: str) -> tuple:
        """(outcome, words) as they may be said: a claim no tool call of this turn backs becomes the honest line;
        a timer claimed and not set is set by Logos, and the time left read from the real timers (7 Dec)."""
        timers_api.speaking(agent, device, on=False)
        if outcome != "ok" or watch.held:
            return outcome, words
        try:
            said = presence.spoken_part(words) or ""
            family = claim_guard.unbacked(said, seen)
            if not family:
                if not seen.complete and claim_guard.enabled() and claim_guard.claims(said, request_words):
                    logger.info("voice: %s via %s: an answer that says something was done, and the turn's tool calls "
                                "are not known (its events were not seen to the end): said as it is", agent, device[:12])
                return outcome, words
            if family in claim_guard.TIMER_FAMILIES:
                return await timer_instead(family, said)
            # Never the words: the family, how long the request was, and where the evidence is from.
            logger.info("voice: %s via %s: said a %s action was done with no such call in the turn (%d tool calls seen "
                        "in the run's events, %d characters heard): not said aloud", agent, device[:12], family,
                        seen.calls, len(text))
            stats.unbacked[(agent, family)] = stats.unbacked.get((agent, family), 0) + 1
            asyncio.ensure_future(post_unbacked(request.app, agent, definition, without_wake(text, agent, definition),
                                                spoken(said), family,
                                                who.username if who is not None and who.known else ""))
            return claim_guard.OUTCOME, claim_guard.could_not(lang)
        except Exception as e:                      # a fault here never mutes the speaker
            logger.warning("voice: the check of what was said was not made (%s)", type(e).__name__)
            return outcome, words

    async def timer_instead(family: str, said: str) -> tuple:
        """The agent said a timer was set (or what is left on one) and no timer tool backs it: Logos sets it from the
        person's own words, or reads the real timers; when it cannot tell what to set, the honest line."""
        username = who.username if who is not None and who.known else ""
        instead, how = await timers_api.instead(request.app, agent, definition, request_words, family, said,
                                                device=device, who=username, lang=lang, context=f"speaker:{device}")
        logger.info("voice: %s via %s: said %s with no timer tool in the turn (%d tool calls seen, %d characters "
                    "heard): Logos %s", agent, device[:12], "a timer was set" if family == "timer" else "what is left on "
                    "the timers", seen.calls, len(text), {"set": "set it itself", "read": "read the real timers"}.get(
                        how, "said it was not set"))
        stats.unbacked[(agent, family)] = stats.unbacked.get((agent, family), 0) + 1
        rr["reason"] = request_record.CLAIMED
        asyncio.ensure_future(post_unbacked(request.app, agent, definition, request_words, spoken(said), family,
                                            username, note=claim_guard.timer_note(spoken(said), family, instead, how)))
        return (TIMER_BY_LOGOS if how in ("set", "read") else TIMER_UNBACKED), instead

    def once_more(outcome: str, words: str) -> str:
        """The family to ask once more about, with thinking, or "": a turn without thinking that called no tool and
        either says a house action was done or says it cannot do one this agent has tools for (5 Dec)."""
        if outcome != "ok" or watch.held or timing["thinking"] or WAIT_S - (time.monotonic() - started) < RETRY_MIN_S:
            return ""
        try:
            return claim_guard.retry_for(presence.spoken_part(words) or "", seen, families_offered(definition))
        except Exception as e:                      # a fault here never mutes the speaker
            logger.warning("voice: whether to ask once more was not worked out (%s)", type(e).__name__)
            return ""

    def afresh(family: str, words: str) -> str:
        """Set the second pass up: a fresh conversation for this speaker (the wrong answer stays out of it), thinking
        on, a note in the agent's chat. Returns the instructions for it."""
        denied = family in (claim_guard.DENIED, claim_guard.DENIED_TOOLS)
        logger.info("voice: %s via %s: no tool call for a %s (%d characters heard): asked once more, with "
                    "thinking", agent, device[:12], "house request answered 'no such thing'" if denied else
                    f"{family} request", len(text))
        stats.retried[(agent, family)] = stats.retried.get((agent, family), 0) + 1
        if denied:
            rr["reason"] = request_record.DENIED       # 7 Dec: "there is no such light", said without looking
            if family == claim_guard.DENIED_TOOLS:
                rr["reason"] = request_record.DENIED_TOOLS     # … after other tools, none the house's (7 Dec)
        asyncio.ensure_future(post_unbacked(request.app, agent, definition, without_wake(text, agent, definition),
                                            spoken(presence.spoken_part(words) or ""), family,
                                            who.username if who is not None and who.known else "", retried=True))
        note_fresh(agent, device)
        timing["thinking"] = timing["retried"] = True
        timing["short"] = False                                    # the second try has the whole prompt and every tool
        base = full_instructions
        base = base.replace(SHORT_RULE, THINK_RULE) if SHORT_RULE in base else f"{base} {THINK_RULE}"
        return f"{base} {claim_guard.DENIED_NOTE}" if denied else base

    def over(gave_up: str = "") -> tuple:
        """A short turn answered NEED_MORE, or said it could not (``gave_up``, its words): the same request goes again,
        in the same conversation, with the whole prompt and every tool. Returns the instructions and the person's turn
        for it (with :data:`NO_ACCESS_NOTE` after the words when it gave up, and a line in the agent's chat)."""
        logger.info("voice: %s via %s: %s (%d characters heard): asked again with every tool", agent, device[:12],
                    "the short turn said it could not, with no tool called" if gave_up else
                    "the short prompt was not enough", len(text))
        stats.handed_over[agent] = stats.handed_over.get(agent, 0) + 1
        timing["short"], timing["handed_over"] = False, True
        if not gave_up:
            return full_instructions, asked
        asyncio.ensure_future(post_unbacked(request.app, agent, definition, without_wake(text, agent, definition), "", "",
                                            who.username if who is not None and who.known else "",
                                            note=no_access_chat_note(spoken(presence.spoken_part(gave_up) or ""))))
        return full_instructions, misheard.with_note(asked, NO_ACCESS_NOTE)

    def lacking(outcome: str, words: str) -> bool:
        """A short turn that called no tool and says it does not know or has no access (22 Dec, above): handed over
        as NEED_MORE is. Not a refusal the house's own second try is for (claim_guard.retry_for)."""
        try:
            if not timing["short"] or outcome != "ok" or watch.held or seen.calls or not seen.complete:
                return False
            said = presence.spoken_part(words) or ""
            if not speaker_tests.on("no_access_full") or claim_guard.retry_for(said, seen, families_offered(definition)):
                return False
            if claim_guard.names_house(request_words):          # a light, a device, a room: the short turn's own tools
                return False
            return gives_up(said)
        except Exception as e:                      # a fault here never mutes the speaker
            logger.warning("voice: whether the short turn gave up was not worked out (%s)", type(e).__name__)
            return False

    def waits_first(first: str) -> bool:
        """Spoken as it comes: a short turn's first sentence that gives up, with no tool called yet, waits for the end."""
        return bool(timing["short"] and not seen.calls and speaker_tests.on("no_access_full") and gives_up(first)
                    and not claim_guard.names_house(request_words))

    def give_up(said: str) -> tuple:
        """The honest line in place of the agent's answer (speaker test firm_second_try): "Sorry, I couldn't do that.",
        and "Did you mean the balcony light?" when Logos has a guess it can do itself (its yes is then done at once)."""
        guess = next((g for g in ctx.guesses if getattr(g, "command", "")), None)
        line = misheard.honest(lang, guess)
        if guess is not None:
            _guessed[device] = (time.monotonic(), agent, guess)
        rr["reason"] = rr["reason"] or request_record.NOT_DONE
        asyncio.ensure_future(post_unbacked(request.app, agent, definition, request_words, spoken(said), "",
                                            who.username if who is not None and who.known else "",
                                            note=misheard.chat_note(spoken(said), line)))
        return misheard.OUTCOME, line

    async def firm(outcome: str, words: str, run: Any, early: str = "") -> tuple:
        """Speaker test firm_second_try (7 Dec, gateway/misheard.py): a spoken command that the agent did nothing for
        (and asked nothing back about), or said it did without doing it, is asked once more in the same conversation
        with a firm note and Logos's guesses; still nothing, the honest line. At most one extra attempt per request:
        after claim_guard's retry (``timing["retried"]``), straight to the honest line. ``run(text, seen, wait)`` makes
        the attempt and returns (outcome, words, what was said of it early). ``early``: the first answer's words
        already said (streamed): then nothing is changed."""
        if not firm_on or routine["ask"] or watch.held or early:
            return outcome, words
        judged = request_words
        q = prev_q
        if followups and q and time.monotonic() - q[0] < ASKED_BACK_S:
            judged = misheard.judged(q[1], request_words)   # the reply, with the question it answers (not one it turns down)
        try:
            said = presence.spoken_part(words) or ""
            if outcome == "ok" and expects_reply(spoken(said)):     # "Would you like me to …?" too: a reply may follow
                _asked_back[device] = (time.monotonic(), spoken(said))
            why = misheard.went_wrong(outcome, said, rr["seens"], judged, ctx.flat)
        except Exception as e:                      # a fault here never mutes the speaker
            logger.warning("voice: whether a command failed was not worked out (%s)", type(e).__name__)
            return outcome, words
        if not why:
            return outcome, words
        left = WAIT_S - (time.monotonic() - started)
        if timing.get("retried") or left < misheard.FIRM_MIN_S:
            logger.info("voice: %s via %s: a command did nothing (%s), %s: the honest line", agent, device[:12], why,
                        "already asked once more" if timing.get("retried") else f"{left:.1f}s left")
            rr["second"] = "failed" if timing.get("retried") else ""
            return give_up(said)
        logger.info("voice: %s via %s: a command did nothing (%s; %d tool calls seen, %d characters heard): asked once "
                    "more, firmly", agent, device[:12], why, sum(s.calls for s in rr["seens"]), len(text))
        asyncio.ensure_future(post_unbacked(request.app, agent, definition, request_words, spoken(said), "",
                                            who.username if who is not None and who.known else "",
                                            note=misheard.chat_note(spoken(said))))
        again = misheard.with_note(voice_id.tagged(request_words, who), misheard.firm_note(
            spoke, judged, spoken(said), why, ctx, timers_api.tm.timerish(request_words), families_offered(definition)))
        nonlocal seen
        t0 = time.monotonic()
        seen = second_seen = new_seen()              # what backed() then checks the answer against
        outcome2, words2, early2 = await run(again, second_seen, max(1.0, left))
        rr["second_s"] = round(time.monotonic() - t0, 2)
        said2 = presence.spoken_part(words2) or "" if outcome2 == "ok" else ""
        if outcome2 == "slow":
            rr["second"] = "slow"                       # the late answer goes to the chat, as for any slow turn
        elif outcome2 == "ok" and misheard.asks_back(said2):
            rr["second"] = "asked"
            _asked_back[device] = (time.monotonic(), spoken(said2))
        elif outcome2 == "ok" and (early2 or not misheard.went_wrong("ok", said2, [second_seen], judged, ctx.flat)):
            rr["second"] = "done" if misheard.did_something([second_seen]) else "answered"
        else:
            rr["second"] = "failed"
        logger.info("voice: %s via %s: the firm second try: %s in %.1fs", agent, device[:12], rr["second"], rr["second_s"])
        if rr["second"] == "failed":
            return give_up(said2 or said)
        return outcome2, words2

    if not timing["stream"]:
        outcome, words = await collect(client, asked, session_id=session_id, instructions=instructions, watch=watch,
                                       seen=seen)
        if timing["short"] and outcome == "ok" and (handed_over(words) or lacking(outcome, words)):
            (instructions, again), seen = over("" if handed_over(words) else words), new_seen()
            outcome, words = await collect(client, again, session_id=session_id, instructions=instructions, watch=watch,
                                           seen=seen, wait=max(1.0, WAIT_S - (time.monotonic() - started)))
        family = once_more(outcome, words)
        if family:
            instructions = afresh(family, words)
            session_id, seen = session_for(agent, device), new_seen()
            turn_origin.register_run(agent, session_id, turn_origin.device_origin(device))
            speaker_privacy.TURNS.start(agent, session_id, watch)
            outcome, words = await collect(client, asked, session_id=session_id, instructions=instructions, watch=watch,
                                           seen=seen, wait=max(1.0, WAIT_S - (time.monotonic() - started)))

        async def run_collect(again: str, second_seen: Any, wait: float) -> tuple:
            got = await collect(client, again, session_id=session_id, instructions=instructions, watch=watch,
                                seen=second_seen, wait=wait)
            return got[0], got[1], ""

        outcome, words = await firm(outcome, words, run_collect)
        outcome, words = await backed(outcome, words)
        return answer(outcome, words, held=watch.held)

    # Spoken as it comes (above, "speaking sooner"): a line of JSON per piece.
    resp = web.StreamResponse(headers={"Content-Type": "application/x-ndjson", "Cache-Control": "no-store"})
    await resp.prepare(request)
    said_first, routine["said"] = routine["said"], ""        # a routine's own answer: said now, the agent's after it

    async def send(words: str, filler: bool) -> None:
        if timing["first_at"] is None:
            timing["first_at"] = time.time()
        timing["filler"] = timing["filler"] or filler
        line = {"type": "speech", "speech": speaker_voice.said(request.app, agent, words), **({"filler": True} if filler else {})}
        if not timing.get("ring_sent"):                 # the colour and the guest flag go on the first line, before any words
            timing["ring_sent"] = True
            line.update(ringx)
        await resp.write((json.dumps(line) + "\n").encode())

    if said_first:
        await send(said_first, False)
    # A command nothing has been done for yet: its first sentence waits for the end of the turn (7 Dec, firm_second_try).
    commanding = firm_on and not routine["ask"] and misheard.command_like(request_words, ctx.flat)

    def hold() -> bool:
        return commanding and not misheard.did_something(rr["seens"])

    from gateway.hermes_client import HermesError
    try:
        outcome, words, early, filler_said = await speak_as_it_comes(
            answer_deltas(client, asked, session_id=session_id, instructions=instructions, seen=seen), send,
            filler=filler_for(lang, timing["thinking"]), filler_after=FILLER_S, watch=watch, seen=seen, hold=hold,
            waits=waits_first)
    except HermesError as e:
        logger.warning("voice: could not start a run: %s", e)
        outcome, words, early, filler_said = "down", DOWN, "", False
    if timing["short"] and outcome == "ok" and not early and (handed_over(words) or lacking(outcome, words)):
        # "[need more]" was never said (it starts with "["), nor a first sentence that gives up (waits_first)
        (instructions, asked_again), seen = over("" if handed_over(words) else words), new_seen()
        try:
            outcome, words, early, again = await speak_as_it_comes(
                answer_deltas(client, asked_again, session_id=session_id, instructions=instructions, seen=seen), send,
                filler="" if filler_said else filler_for(lang, False),
                filler_after=max(0.0, FILLER_S - (time.monotonic() - started)),
                wait=max(1.0, WAIT_S - (time.monotonic() - started)), watch=watch, seen=seen, hold=hold)
            filler_said = filler_said or again
        except HermesError as e:
            logger.warning("voice: could not start the run with every tool: %s", e)
            outcome, words, early = "down", DOWN, ""
    family = once_more(outcome, words)
    if family:
        instructions = afresh(family, words)
        session_id, seen = session_for(agent, device), new_seen()
        turn_origin.register_run(agent, session_id, turn_origin.device_origin(device))
        speaker_privacy.TURNS.start(agent, session_id, watch)
        await send(filler_for(lang, True), True)                 # "Let me think."
        try:
            outcome, words, early, _ = await speak_as_it_comes(
                answer_deltas(client, asked, session_id=session_id, instructions=instructions, seen=seen), send,
                filler="", filler_after=WAIT_S * 2, wait=max(1.0, WAIT_S - (time.monotonic() - started)),
                watch=watch, seen=seen, hold=hold)
        except HermesError as e:
            logger.warning("voice: could not start the second run: %s", e)
            outcome, words, early = "down", DOWN, ""
    streamed: dict = {}

    async def run_stream(again: str, second_seen: Any, wait: float) -> tuple:
        nonlocal filler_said
        try:
            got = await speak_as_it_comes(
                answer_deltas(client, again, session_id=session_id, instructions=instructions, seen=second_seen), send,
                filler="" if filler_said else filler_for(lang, False),
                filler_after=max(0.0, FILLER_S - (time.monotonic() - started)), wait=wait, watch=watch, seen=second_seen,
                hold=hold)
        except HermesError as e:
            logger.warning("voice: could not start the firm second try: %s", e)
            got = ("down", DOWN, "", False)
        filler_said = filler_said or got[3]
        streamed["early"] = got[2]
        return got[0], got[1], got[2]

    outcome, words = await firm(outcome, words, run_stream, early)
    if "early" in streamed:
        early = streamed["early"]                   # the firm try's own first sentence, if it was said already
    outcome, words = await backed(outcome, words)
    out = finish(outcome, words, held=watch.held)
    said = out.pop("said", "") or ""
    rest = rest_after(said, spoken(early)) if early and out["speech"] else said
    if rest:
        line = {"type": "speech", "speech": speaker_voice.said(request.app, agent, rest)}
        if not timing.get("ring_sent"):
            timing["ring_sent"] = True
            line.update(ringx)
        await resp.write((json.dumps(line) + "\n").encode())
    await resp.write((json.dumps({"type": "end", **out}) + "\n").encode())
    await resp.write_eof()
    return resp


async def _wake_signals(runtime: Any, text: str, detection: Optional[dict], followup: bool, answered: str = "") -> None:
    """Missed and false wakes this turn shows (gateway/voice_learn.py wake_signals). Never raises."""
    try:
        phrases = await asyncio.to_thread(voice_learn.wake_phrases, runtime) if runtime is not None else []
        await asyncio.to_thread(voice_learn.wake_signals, text, phrases, detection, followup, answered)
    except Exception as e:
        logger.info("voice: wake signals not kept (%s)", type(e).__name__)


def _own_chat(app: Any, agent: str, username: str) -> bool:
    """Whether this person's private requests to this household agent go to their own chat with it now (their switch,
    and a chat they joined: gateway/speaker_private.py), from what is kept (no Matrix call). Never raises."""
    try:
        from gateway import speaker_private
        rooms = speaker_private._rooms(app)
        entry = rooms.get(agent, username) if rooms is not None else {}
        return entry.get("state") == speaker_private.JOINED and speaker_private.wanted_by(username)
    except Exception:
        return False


def language_rule(heard: str, lang: str) -> str:
    """What to tell the agent about the language of its answer."""
    if heard != lang:
        return ANSWER_IN.format(heard=speech_lang.name(heard), lang=speech_lang.name(lang))
    return IN_FRENCH if lang == "fr" else IN_ENGLISH


def probe_time(env: Optional[Mapping[str, str]] = None) -> Optional[tuple[int, int]]:
    raw = (env if env is not None else os.environ).get(PROBE_AT_ENV, PROBE_AT).strip().lower()
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", raw)
    if not m or int(m[1]) > 23 or int(m[2]) > 59:
        return None
    return int(m[1]), int(m[2])


def seconds_until(at: tuple[int, int], now: datetime) -> float:
    target = now.replace(hour=at[0], minute=at[1], second=0, microsecond=0)
    if target <= now:
        from datetime import timedelta
        target += timedelta(days=1)
    return (target - now).total_seconds()


async def run_probe(app: "Any", agent: Optional[str] = None) -> None:
    """Ask the fixed questions in a fresh conversation and record both times."""
    agent = agent or os.environ.get("LOGOS_VOICE_AGENT") or DEFAULT_AGENT
    links = app.get("agent_links")
    if links is None:
        return
    try:
        definition = await asyncio.to_thread(links.runtime.load, agent)
        await links.health(agent)
        client = await links.client(agent)
    except Exception as e:
        logger.info("voice probe: %s not reachable, skipped: %s", agent, e)
        return
    from gateway import agent_chat
    try:
        async for payload in agent_chat.wake_model(definition.get("model") or {}, links.runtime.runner.http,
                                                   backup=await asyncio.to_thread(agent_chat.has_backup, definition)):
            if payload.get("error_type") == agent_chat.MODEL_OFF:
                logger.info("voice probe: the model server is off, skipped")
                return
    except Exception:
        pass
    model = model_of(definition)
    session_id = f"voice-probe-{_SAFE.sub('-', agent)}-{datetime.now():%Y%m%d-%H%M%S}"
    turn_origin.register_run(agent, session_id, "job:probe")        # not a person: the probe asks two fixed questions
    for turn, question in zip(("first", "followup"), PROBE):
        t0 = time.monotonic()
        outcome, _ = await collect(client, question, session_id=session_id, wait=180.0)
        sec = time.monotonic() - t0
        app["voice_stats"].probe[(agent, model, turn)] = (sec, outcome, time.time())
        logger.info("voice probe: %s %s %s in %.1fs", agent, turn, outcome, sec)
        if outcome != "ok":
            return


async def _probe_loop(app: "Any") -> None:
    at = probe_time()
    if at is None:
        return
    while True:
        await asyncio.sleep(seconds_until(at, datetime.now()))
        try:
            await run_probe(app)
        except Exception as e:  # never take the dashboard down
            logger.warning("voice probe failed: %s", e)
        await asyncio.sleep(61)


async def _start_probe(app: "Any") -> None:
    app["voice_probe_task"] = asyncio.ensure_future(_probe_loop(app))


async def _stop_probe(app: "Any") -> None:
    task = app.get("voice_probe_task")
    if task:
        task.cancel()


def register(app: "Any") -> None:
    token()  # made now, so it can be copied into Home Assistant before the first request
    app["voice_stats"] = Stats()
    app["voice_offered"] = {}
    from gateway import model_ready
    model_ready._state(app)      # whether the model can answer, as last asked: made now, not on a started app
    app.router.add_post(PATH, handle_converse)
    from gateway import speaker_tv
    speaker_tv.register(app)                      # 16 Dec: tells the speech-to-text container whether the TV is on
    app.on_startup.append(_start_probe)
    app.on_cleanup.append(_stop_probe)
    app.on_startup.append(_clear_kept_file)
