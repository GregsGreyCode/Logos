"""Where a tapped notification lands (Dec 13: "it sent me to the Models page but not to where I needed to be").

Every link a notification carries must be a screen the router has, and a ``?at=`` must name a block that page draws."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GATEWAY = ROOT / "gateway"
UI = GATEWAY / "ui"
LINK = re.compile(r"""["']link["']\s*:\s*f?["'](#/[^"']*)["']""")


def _routes() -> set:
    app = (UI / "app.js").read_text()
    names = set(re.findall(r"^  (\w+): later\(", app, re.M)) | {"home", "calendar", "noticeboard", "vault"}
    return names


def _links():
    for path in sorted(GATEWAY.glob("*.py")):
        for n, line in enumerate(path.read_text().splitlines(), 1):
            for m in LINK.finditer(line):
                yield path.name, n, m.group(1)


def test_every_notification_link_is_a_screen_that_exists():
    routes = _routes()
    bad = [(f, n, link) for f, n, link in _links() if not re.match(r"#/([a-z-]+)", link) or re.match(r"#/([a-z-]+)", link).group(1) not in routes]
    assert bad == []                    # "#/notifications" was one: it is "#/noticeboard"


def test_a_link_to_a_panel_names_one_the_manage_tab_draws():
    ids = set()
    for f in ("models.js", "model-pc.js", "testing-ground.js", "models-ui.js", "model-fixes.js"):
        ids |= set(re.findall(r"panel\(\{ id: '([a-z-]+)'", (UI / f).read_text()))
    seen = 0
    for f, n, link in _links():
        if link.startswith("#/models"):
            m = re.match(r"#/models/manage\?at=([a-z-]+)$", link)
            assert m, (f, n, link)           # a model alert opens Manage at a panel, not the Overview's top
            assert m.group(1) in ids, (f, n, link)
            seen += 1
    assert seen == 4


def test_the_model_notifications_point_at_what_they_ask_about():
    src = {p: (GATEWAY / p).read_text() for p in ("testing_ground.py", "model_pc_watch.py", "impostor.py", "dashboard_api.py")}
    assert src["testing_ground.py"].count('"link": "#/models/manage?at=ground"') == 2          # the switch, and the night that compared nothing
    assert '"link": "#/models/manage?at=pc"' in src["model_pc_watch.py"]
    assert '"link": "#/noticeboard", "room": "speaker-claim"' in src["impostor.py"]
    assert 'f"#/agents/{name}/settings"' in src["dashboard_api.py"]               # where Start is
