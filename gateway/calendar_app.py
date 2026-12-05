"""The Calendar as an app of its own (4 Dec): how the one dashboard page becomes the Calendar app's entry.

Pure text work, nothing imported from Logos, so the screen checks' fake server (tests/ui/serve.py) serves exactly what the real one does.
"""
from __future__ import annotations

import os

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
    # The logo that breathes while the app's scripts load (5 Dec) is the Calendar app's own.
    ("background: url(/static/logo.svg) center / contain no-repeat;", "background: url(/static/calendar.svg) center / contain no-repeat;"),
)


def calendar_entry_html(html: str) -> str:
    """The dashboard's page as the Calendar app's entry: the calendar manifest and icon, and Calendar first."""
    for old, new in _CALENDAR_HEAD:
        if old not in html:
            raise ValueError(f"app.html has no {old!r}: the Calendar app's entry cannot be made")
        html = html.replace(old, new, 1)
    return html


_LOGIN_LOGO = ('<img src="/static/logo.svg" alt="Logos" class="logo-img', '<img src="/static/calendar.svg" alt="Logos Calendar" class="logo-img')


def calendar_login_html(html: str) -> str:
    """The sign-in page inside the Calendar app's address, so signing in again happens in the app, not a browser bar.
    Its logo (breathing while it finds out whether you are signed in) is the Calendar app's own."""
    html = html.replace(*_LOGIN_LOGO, 1)
    return html.replace("</head>", '<link rel="manifest" href="/static/calendar.webmanifest">\n'
                                   '<link rel="apple-touch-icon" href="/static/calendar-touch.png">\n</head>', 1)


# ── The Calendar app at an address of its own (4 Dec, later the same day) ───────────────────────────────────────
# Chrome on Android does not offer to install /calendar on a phone that has Logos installed: Logos's own scope is
# "/", and an address inside an installed app's scope is offered "Open Logos", not "Install". An app is told apart by
# its origin first, so the Calendar app can also be given a host name of its own (calendar.example.org beside
# logos.example.org), sent by the reverse proxy to this same dashboard. On that host "/" IS the Calendar app: the
# same page with a manifest whose identity, start and scope are that host's root (assets/calendar-host.webmanifest).
# Optional: with LOGOS_CALENDAR_HOST unset nothing here is used and every address answers as before.
#
# Which host a request came for is read from its Host header alone (the dashboard reads no X-Forwarded-* anywhere),
# so the reverse proxy must pass Host through unchanged. Nothing is trusted on it: it only picks which manifest and
# first screen the same signed-in page gets. Sign-in cookies have no Domain, so that host has its own sign-in.
HOST_ENV = "LOGOS_CALENDAR_HOST"
HOST_MANIFEST = "/static/calendar-host.webmanifest"
_APP_MANIFEST = "/static/calendar.webmanifest"


def _host_only(value: str, setting: bool = False) -> str:
    """A host name as it is compared: lower case, no port or trailing dot ("" if it is not one). The machine's
    setting may also be written as an address (https://name/); a request's Host header may not."""
    v = (value or "").strip().lower()
    if setting:
        if "://" in v:
            v = v.split("://", 1)[1]
        v = v.split("/", 1)[0]
    if v.startswith("["):                                   # an IPv6 literal: [::1]:8091
        v = v.split("]", 1)[0] + "]"
    elif v.count(":") == 1:
        v = v.split(":", 1)[0]
    v = v.rstrip(".")
    return v if v and all(c.isalnum() or c in "-.[]:" for c in v) else ""


def calendar_host(environ=None) -> str:
    """The Calendar app's own host name on this machine, or "" (the usual case: there is none)."""
    return _host_only((os.environ if environ is None else environ).get(HOST_ENV, ""), setting=True)


def on_calendar_host(host_header: str, environ=None) -> bool:
    """Whether a request with this Host header came for the Calendar app's own host."""
    want = calendar_host(environ)
    return bool(want) and _host_only(host_header) == want


def calendar_host_entry_html(html: str) -> str:
    """The dashboard's page as the Calendar app at the root of its own host: its manifest is that host's, and the
    page is told its sign-in page is the plain /login (which returns to "/", this app's start)."""
    out = calendar_entry_html(html).replace(_APP_MANIFEST, HOST_MANIFEST, 1)
    return out.replace("window.LOGOS_ENTRY = 'calendar'; ", "window.LOGOS_ENTRY = 'calendar'; window.LOGOS_ENTRY_ROOT = true; ", 1)


def calendar_host_login_html(html: str) -> str:
    """The sign-in page on the Calendar app's own host."""
    return calendar_login_html(html).replace(_APP_MANIFEST, HOST_MANIFEST, 1)
