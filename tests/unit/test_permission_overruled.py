"""A person's own switch that Settings › Permissions overrules (4 Dec: "whatever's more clear"): the page is told, so
it shows the switch off and greyed with a line saying where it was turned off. What the person chose is kept."""
from gateway import agent_settings_api as S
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


# 7 Dec: the household's quick commands switch is gone (the Permissions cell is the one off switch), and with it
# FastHome.overruled: tests/unit/test_fast_home.py checks the cell stops them.


