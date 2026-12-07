"""The speaker never says a house action happened when nothing was sent (gateway/claim_guard.py, 4 Dec)."""
import pytest

from gateway import claim_guard as cg

CLAIMS = [
    # 4 Dec, at the speaker, with no tool call made
    ("Hoovering the hallway now.", ["vacuum"]),
    ("Already sending it — hoovering the hallway as we speak.", ["vacuum"]),
    ("Hoovering the hallway.", ["vacuum"]),
    ("OK, mopping the kitchen.", ["vacuum"]),
    ("Sure, vacuuming the study now.", ["vacuum"]),
    ("I'm hoovering the hall and the kitchen.", ["vacuum"]),
    ("I've started cleaning the kitchen.", ["vacuum"]),
    ("I've sent the robot to the kitchen.", ["vacuum"]),
    ("Sending the hoover home.", ["vacuum"]),
    ("I've stopped the hoover.", ["vacuum"]),
    ("Done. The robot is on its way to the hall.", ["vacuum"]),
    ("On it. Already sending it. The hoover has a full battery.", ["vacuum"]),
    ("I've turned off the kitchen lights.", ["light"]),
    ("Turning the lamp on.", ["light"]),
    ("Done, kitchen lights off.", ["light"]),
    ("OK, the lights are off now.", ["light"]),
    ("The study lights are now on.", ["light"]),
    ("Kitchen lights turned off.", ["light"]),
    ("I dimmed the lights in the study to 30 percent.", ["light"]),
    ("I've switched the heater plug off.", ["switch"]),
    ("Done, the fan plug is on.", ["switch"]),
    ("The plug is now off.", ["switch"]),
    ("I've set the movie scene.", ["scene"]),
    ("I've turned off the lights and I'm hoovering the hall.", ["vacuum", "light"]),
    ("J'ai éteint les lumières du salon.", ["light"]),
    ("Voilà, les lumières sont éteintes.", ["light"]),
    ("J'ai lancé l'aspirateur dans la cuisine.", ["vacuum"]),
    ("Je passe l'aspirateur dans le couloir.", ["vacuum"]),
    ("L'aspirateur est parti.", ["vacuum"]),
    ("J'ai allumé la prise du bureau.", ["switch"]),
]

NOT_CLAIMS = [
    "",
    "It's twenty past nine.",
    "Shall I hoover the hallway?",
    "Do you want me to turn off the kitchen lights?",
    "I can hoover the hallway if you like.",
    "I'll hoover the hallway once you're out.",
    "I can't hoover the hallway: the robot is not answering.",
    "I couldn't turn off the lights just now.",
    "I still don't have a tool to control a hoover, so I can't send it over the hallway.",
    "Sorry, I wasn't able to start the hoover.",
    "The robot is docked and fully charged.",
    "The robot is hoovering the kitchen.",                      # a report (from its status), not what the agent did
    "The hoover finished the hall at ten past three.",
    "The kitchen lights are on.",
    "The kitchen lights are off and the study lamp is on.",
    "The hallway lights are switched off.",
    "The heater plug is off.",
    "Which room would you like cleaned?",
    "The robot didn't start: its water tank is full.",
    "Nothing was started. The rooms are the kitchen, the hall and the study.",
    "Your request was not processed. Send it again if you still want me to carry it out.",
    "Cleaning the oven is on your list for Saturday.",
    "I've added light bulbs to the shopping list.",
    # "I've set a timer for ten minutes." is a claim since 7 Dec (family timer): tests/unit/test_timer_honesty.py
    "I've put the dentist in the calendar for Tuesday.",
    "Turning to the weather: light rain this afternoon.",
    "You could try saying hoover the hall.",
    "Tu veux que j'éteigne les lumières ?",
    "Je ne peux pas lancer l'aspirateur.",
    "Les lumières du salon sont allumées.",
    "L'aspirateur est à sa base.",
    "Je vais passer l'aspirateur dans le couloir.",
]


@pytest.mark.parametrize("text,families", CLAIMS)
def test_what_claims_an_action(text, families):
    assert cg.claims(text) == families


@pytest.mark.parametrize("text", NOT_CLAIMS)
def test_what_claims_nothing(text):
    assert cg.claims(text) == []


def seen(*tools, complete=True):
    s = cg.Seen()
    for t in tools:
        s.see(t)
    s.complete = complete
    return s


def test_a_command_that_failed_backs_nothing():
    """5 Dec: a call counts while it runs, and no longer once its result says it was not done (the house service's
    "Not done: …", however hermes wraps it) or the run marks it failed. Another call of the family that went through
    still backs the claim."""
    said = "Hoovering the hallway now."
    s = seen("mcp__house__clean_rooms")
    assert cg.unbacked(said, s) == ""                                               # started: counts while it runs
    s.result("mcp__house__clean_rooms", '{"result": "Not done: The robot vacuum is on its dock already."}')
    assert cg.unbacked(said, s) == "vacuum" and not cg.looks_unbacked(said, None)
    s = seen("set_lights")
    s.result("set_lights", "", failed=True)                                         # the run's own error flag
    assert cg.unbacked("I've turned off the kitchen lights.", s) == "light"
    s = seen("set_lights", "set_lights")                                            # one failed, one went through
    s.result("set_lights", "Not done: None of those lights can change colour.")
    s.result("set_lights", '{"result": "{\\"done\\": \\"off\\", \\"ids\\": []}"}')
    assert cg.unbacked("I've turned off the kitchen lights.", s) == ""
    s = seen("clean_rooms")
    s.result("clean_rooms", '{"result": "{\\"started\\": \\"vacuum\\", \\"note\\": \\"Sent to the robot.\\"}"}')
    assert cg.unbacked(said, s) == ""                                               # a result that went through
    assert s.calls == 1 and seen().calls == 0


def test_a_failed_call_still_counts_as_a_call_for_the_retry():
    """A refusal after a call that failed ("I can't: the robot is on its dock") is the house's answer, not one made of
    nothing: it is not asked again."""
    s = seen("clean_rooms")
    s.result("clean_rooms", "Not done: The robot vacuum is on its dock already.")
    assert cg.retry_for("I can't hoover the hall: the robot is on its dock.", s) == ""


def test_a_claim_with_no_call_is_unbacked_and_one_with_its_call_is_not():
    said = "Hoovering the hallway now."
    assert cg.unbacked(said, seen()) == "vacuum"
    assert cg.unbacked(said, seen("mcp__house__vacuum_status")) == "vacuum"          # looking is not doing
    assert cg.unbacked(said, seen("mcp__house__list_lights", "mcp__calendar__list_events")) == "vacuum"
    assert cg.unbacked(said, seen("mcp__house__clean_rooms")) == ""
    assert cg.unbacked("I've sent the hoover home.", seen("vacuum_control")) == ""
    assert cg.unbacked("I've turned off the kitchen lights.", seen()) == "light"
    assert cg.unbacked("I've turned off the kitchen lights.", seen("mcp__house__set_lights")) == ""
    assert cg.unbacked("Done, the lights are off.", seen("mcp__house__activate_scene")) == ""       # a scene sets lights
    assert cg.unbacked("I've turned the lamp off.", seen("mcp__house__set_switches")) == ""          # a lamp on a plug
    assert cg.unbacked("I've turned them back off: the lights are off now.", seen("undo_quick_command")) == ""
    # two things said, one done: the other is still unbacked
    assert cg.unbacked("I've turned off the lights and I'm hoovering the hall.", seen("set_lights")) == "vacuum"


def test_no_claim_is_never_unbacked():
    for text in NOT_CLAIMS:
        assert cg.unbacked(text, seen()) == ""


def test_without_evidence_nothing_is_held_back():
    said = "Hoovering the hallway now."
    assert cg.unbacked(said, None) == ""
    assert cg.unbacked(said, seen(complete=False)) == ""             # the run was not followed to its end


def test_the_switch():
    said = "Hoovering the hallway now."
    for off in ("off", "0", "false", "no", " OFF "):
        assert cg.unbacked(said, seen(), env={cg.ENV: off}) == ""
        assert not cg.looks_unbacked(said, seen(), env={cg.ENV: off})
    for on in ("", "on", "1"):
        assert cg.unbacked(said, seen(), env={cg.ENV: on}) == "vacuum"


def test_a_first_sentence_waits_only_when_it_claims_what_no_call_backs_yet():
    assert cg.looks_unbacked("Hoovering the hallway now.", cg.Seen())
    assert not cg.looks_unbacked("Hoovering the hallway now.", seen("clean_rooms", complete=False))
    assert not cg.looks_unbacked("It's twenty past nine.", cg.Seen())
    assert not cg.looks_unbacked("The robot is docked.", cg.Seen())
    assert not cg.looks_unbacked("Hoovering the hallway now.", None)


def test_tools_by_their_own_name_whatever_the_prefix():
    assert cg.families_of("mcp__house__clean_rooms") == {"vacuum"}
    assert cg.families_of("house.vacuum_control") == {"vacuum"}
    assert cg.families_of("mcp__house__vacuum_status") == frozenset()
    assert "light" in cg.families_of("set_lights") and "scene" in cg.families_of("activate_scene")
    # A calendar entry backs a reminder said to be set (7 Dec), and nothing in the house.
    assert cg.families_of("mcp__calendar__add_event") == {"timer"} and cg.families_of(None) == frozenset()


def test_the_line_said_instead_and_the_chat_note():
    assert cg.could_not("en") == cg.COULD_NOT and cg.could_not("fr") == cg.COULD_NOT_FR
    assert cg.claims(cg.COULD_NOT) == [] and cg.claims(cg.COULD_NOT_FR) == []
    note = cg.chat_note("Hoovering the hallway now.", "vacuum")
    assert "“Hoovering the hallway now.”" in note and "robot vacuum" in note and cg.COULD_NOT in note


def test_hermes_names_its_mcp_tools_with_one_underscore():
    # What really arrives (hermes tools/mcp_tool.py: mcp_<server>_<tool>); before 7 Dec none of these backed anything.
    assert cg.families_of("mcp_house_set_lights") == cg.families_of("mcp__house__set_lights") == {"light", "switch", "scene"}
    assert "vacuum" in cg.families_of("mcp_house_clean_rooms")
    assert cg.families_of("mcp_house_vacuum_status") == frozenset()
    s = cg.Seen()
    s.see("mcp_house_set_lights")
    assert s.backed("light")
    s.result("mcp_house_set_lights", '{"result": "Not done: no such light"}')
    assert not s.backed("light")


def test_a_typographic_apostrophe_is_still_a_claim():
    assert cg.claims("I’ve turned off the kitchen lights.") == cg.claims("I've turned off the kitchen lights.") == ["light"]
    assert cg.claims("J’ai lancé l’aspirateur.") == ["vacuum"]
    assert cg.claims("I can’t turn off the lights.") == []


# ── a question answered from a read tool is a report, not a claim (7 Dec) ───────────────────────────────────

def asked_seen(asked, *tools):
    s = seen(*tools)
    s.asked = asked
    return s


@pytest.mark.parametrize("asked,tool,reply,family", [
    ("is the balcony light on", "mcp_house_list_lights", "Yes, the balcony light is on.", ""),
    ("are the kitchen lights on", "mcp_house_list_lights", "Yep, the kitchen lights are on at 40%.", ""),
    ("is the kettle plug on", "mcp_house_list_switches", "Yes, the kettle plug is on.", ""),
    ("what's the hoover doing", "mcp_house_vacuum_status", "Cleaning the kitchen right now.", ""),
    ("where is the robot", "mcp_house_vacuum_status", "The robot is heading back to its dock.", ""),
    ("la lumière du balcon est allumée ?", "mcp_house_list_lights", "Oui, la lumière du balcon est allumée.", ""),
    ("what timers do you have", "list_timers", "Your pasta timer is running, 4 minutes left.", ""),
    ("turn off the kitchen lights", "mcp_house_list_lights", "I've turned off the kitchen lights.", "light"),
    # a question with no tool at all is still made of nothing
    ("is the balcony light on", None, "Yes, the balcony light is on.", "light"),
    ("what timers do you have", None, "Your pasta timer is running, 4 minutes left.", "timer_left"),
    # not a question: the read tool backs nothing; a polite command with a question mark is a command
    ("the kettle plug", "mcp_house_list_switches", "Yes, the kettle plug is on.", "switch"),
    ("can you turn off the kitchen lights?", "mcp_house_list_lights", "I've turned off the kitchen lights.", "light"),
    ("set a timer", "list_timers", "I've set a 10 minute timer.", "timer"),
])
def test_a_question_answered_from_its_read_tool(asked, tool, reply, family):
    assert cg.unbacked(reply, asked_seen(asked, *([tool] if tool else []))) == family


def test_what_asks():
    for q in ("is the balcony light on", "What timers do you have", "where's the robot?", "la lumière est allumée ?",
              "Est-ce que la lumière est allumée", "quel minuteur tourne", "any timers running", "Hey, is it on?"):
        assert cg.asks(q), q
    for c in ("turn off the kitchen lights", "can you turn off the lights?", "Could you dim the lounge?",
              "would you mind turning off the balcony for me?", "tu peux éteindre la cuisine ?", "", "lights off please"):
        assert not cg.asks(c), c


def test_a_failed_read_backs_nothing_even_for_a_question():
    s = asked_seen("is the balcony light on", "mcp_house_list_lights")
    s.result("mcp_house_list_lights", "", failed=True)
    assert cg.unbacked("Yes, the balcony light is on.", s) == "light"


# ── "there is no such light", said without looking (7 Dec) ─────────────────────────────────────────────────

DENIALS = [
    "I don't have any devices that control the balcony sun such as blinds or shades.",
    "There are no devices set up on the balcony.",
    "Sorry, there are no lights on the balcony.",
    "I can't find a balcony light.",
    "There isn't a light in the garden.",
    "No devices set up on the balcony.",
    "The balcony light doesn't exist.",
    "Je n'ai pas de lumière sur le balcon.",
    "Il n'y a pas de lampe dans le jardin.",
    "Je ne trouve pas de prise dans la cuisine.",
]
NOT_DENIALS = [
    "", "It is sunny on the balcony.", "No problem, the lights are off.", "The balcony light is off.",
    "I don't have a tool for the lights.", "Is there a light on the balcony?", "There are no meetings today.",
    "I've turned off the balcony light.",
]


@pytest.mark.parametrize("text", DENIALS)
def test_what_denies(text):
    assert cg.denies(text)


@pytest.mark.parametrize("text", NOT_DENIALS)
def test_what_denies_nothing(text):
    assert not cg.denies(text)


def test_a_denial_with_no_tool_call_is_asked_once_more():
    said = "I don't have any devices that control the balcony sun such as blinds or shades."
    assert cg.retry_for(said, asked_seen("Sun on the balcony? Turn it off."), ["light", "scene"]) == cg.DENIED
    assert cg.retry_for("there are no devices set up on the balcony",
                        asked_seen("Would you mind turning off the balcony for me?"), ["light"]) == cg.DENIED
    assert cg.retry_for("Je n'ai pas de lumière sur le balcon.", asked_seen("Éteins le balcon"), ["light"]) == cg.DENIED
    # after a tool call it is the house's answer; a request not about the house; an agent with no house tools; off
    assert cg.retry_for(said, asked_seen("Sun on the balcony? Turn it off.", "mcp_house_list_lights"), ["light"]) == ""
    assert cg.retry_for("There are no devices for that.", asked_seen("what is the weather tomorrow"), ["light"]) == ""
    assert cg.retry_for(said, asked_seen("Sun on the balcony? Turn it off."), []) == ""
    assert cg.retry_for(said, asked_seen("Sun on the balcony? Turn it off."), ["light"], env={cg.RETRY_ENV: "off"}) == ""
    assert cg.retry_for(said, seen(complete=False), ["light"]) == ""
    # a streamed first sentence that denies waits for the end of the turn
    assert cg.looks_refusal(said, asked_seen("turn off the balcony"))
    assert not cg.looks_refusal(said, asked_seen("turn off the balcony", "mcp_house_list_lights"))
    assert not cg.looks_refusal("There are no meetings today.", asked_seen("what's on today"))


def test_a_question_answered_after_a_read_tool_is_neither_unbacked_nor_a_denial():
    s = asked_seen("is there a light on the balcony", "mcp_house_list_lights")
    assert cg.retry_for("There are no lights on the balcony.", s, ["light"]) == ""
    assert cg.retry_for("Yes, the balcony light is on.", s, ["light"]) == ""


def test_the_note_for_a_denial():
    note = cg.retry_note("There are no lights on the balcony.", cg.DENIED)
    assert "without checking" in note and "“There are no lights on the balcony.”" in note
    assert "list_lights" in cg.DENIED_NOTE and "list_switches" in cg.DENIED_NOTE and "list_scenes" in cg.DENIED_NOTE
