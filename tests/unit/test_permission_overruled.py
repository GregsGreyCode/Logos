"""A person's own switch that Settings › Permissions overrules (4 Dec: "whatever's more clear"): the page is told, so
it shows the switch off and greyed with a line saying where it was turned off. What the person chose is kept."""
from gateway import agent_settings_api as S
from gateway import fast_home_api as fha
from gateway import permission_table as pt


def env_of(tmp_path):
    return {"LOGOS_HOME": str(tmp_path), "HOME": str(tmp_path)}


def test_drafts_in_the_mailbox_are_overruled_by_the_drafts_cell_or_by_reading(tmp_path):
    env = env_of(tmp_path)
    assert S.mail_drafts_lowered(env, "alpha") is False                      # no table: nothing overruled
    for cells, want in (({"email.draft": "suggest"}, True), ({"email.draft": "none"}, True),
                        ({"email.read": "none"}, True), ({"calendar.from_email": "none"}, False),
                        ({"email.draft": "act_tell"}, False)):
        pt.save(env, "household", {"agents": {"alpha": cells}})
        assert S.mail_drafts_lowered(env, "alpha") is want, cells
        assert S.mail_drafts_lowered(env, "beta") is False                   # only that agent
    pt.save(env, "household", {"agents": {}})
    assert S.mail_drafts_lowered(env, "alpha") is False                      # raised again: the switch comes back


def test_dates_from_email_are_overruled_by_their_cell_or_by_reading(tmp_path):
    env = env_of(tmp_path)
    for cells, want in (({"calendar.from_email": "none"}, True), ({"email.read": "none"}, True),
                        ({"email.draft": "none"}, False)):
        pt.save(env, "household", {"agents": {"alpha": cells}})
        assert S.mail_calendar_lowered(env, "alpha") is want, cells


def test_quick_commands_are_overruled_only_when_every_agent_of_the_household_has_them_off(tmp_path, monkeypatch):
    env = env_of(tmp_path)
    fast = object.__new__(fha.FastHome)
    fast.env = env
    off = set()
    monkeypatch.setattr(fha.FastHome, "off", lambda self, n: n in off)
    monkeypatch.setattr(fha, "household_of", lambda env, a, first_owners=lambda: (): a.get("home"))
    lights = {"house": {"enabled": True, "domains": ["light", "scene"]}}
    agents = {"alpha": {**lights, "home": "h1"}, "home": {**lights, "home": "h1"},
              "other": {**lights, "home": "h2"}, "lists": {"house": {"enabled": True, "domains": ["todo"]}, "home": "h1"}}
    assert fast.overruled("h1", agents) is False
    off.add("alpha")
    assert fast.overruled("h1", agents) is False                             # one of them still has them
    off.add("home")
    assert fast.overruled("h1", agents) is True                              # every agent with the lights, off
    assert fast.overruled("h2", agents) is False                             # another household is not touched
    assert fast.overruled("h3", agents) is False                             # none has the lights: nothing to say
