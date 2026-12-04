"""The Calendar as an app of its own (4 Dec): how the one dashboard page becomes the Calendar app's entry.

Pure text work, no imports, so the screen checks' fake server (tests/ui/serve.py) serves exactly what the real one does.
"""
from __future__ import annotations

#: The Calendar as an app of its own (4 Dec): the same page, entered at /calendar. What differs is only what an
#: install needs: its own manifest (its own name, icon and identity, assets/calendar.webmanifest, scope /calendar)
#: and where it starts. Everything else is the one dashboard: its screens are all behind the # of this address, so
#: moving to Home or a chat never leaves /calendar and the installed app never shows a browser bar.
CALENDAR_ENTRY = "/calendar"
_CALENDAR_HEAD = (
    ('<link rel="manifest" href="/static/manifest.webmanifest">', '<link rel="manifest" href="/static/calendar.webmanifest">'),
    ('<link rel="apple-touch-icon" href="/static/apple-touch-icon.png">', '<link rel="apple-touch-icon" href="/static/calendar-touch.png">'),
    ("<title>Logos</title>",
     "<title>Logos Calendar</title>\n"
     "<script>window.LOGOS_ENTRY = 'calendar'; "
     "if (!location.hash || location.hash === '#' || location.hash === '#/') { "
     "try { history.replaceState(history.state, '', '#/calendar'); } catch (e) { location.hash = '#/calendar'; } }</script>"),
)


def calendar_entry_html(html: str) -> str:
    """The dashboard's page as the Calendar app's entry: the calendar manifest and icon, and Calendar first."""
    for old, new in _CALENDAR_HEAD:
        if old not in html:
            raise ValueError(f"app.html has no {old!r}: the Calendar app's entry cannot be made")
        html = html.replace(old, new, 1)
    return html


def calendar_login_html(html: str) -> str:
    """The sign-in page inside the Calendar app's address, so signing in again happens in the app, not a browser bar."""
    return html.replace("</head>", '<link rel="manifest" href="/static/calendar.webmanifest">\n'
                                   '<link rel="apple-touch-icon" href="/static/calendar-touch.png">\n</head>', 1)
