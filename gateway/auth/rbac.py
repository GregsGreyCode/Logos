"""Role-based access control: two roles (admin, user) and their permissions.

v2 has two people on it, so v1's four-role matrix collapsed to two in S1.6.
The permission names are the ones handlers in ``gateway/`` still check via
``require_permission`` / ``has_permission``.

Everything an admin may do that a member may not is a named *admin capability*
in ``ADMIN`` below, and every check goes through ``is_admin(user, capability)``
or the ``require_admin(capability)`` decorator (gateway/auth/middleware.py).
Nothing outside gateway/auth compares a role with ``"admin"`` itself
(tests/gateway/test_admin_capabilities.py fails if something does), and every
route listed here must refuse a member (same test). docs/roles.md lists them.

Each capability has a ``scope``:

* ``"logos"``: the whole install (updates, models, metrics, the servers
  widgets, people across households). Only whoever manages Logos.
* ``"household"``: something done for one household's people and agents
  (permissions, the speaker button, voice tuning, ...). Whoever manages Logos,
  and a *household admin* of that household (listed with the household in
  gateway/households.py, made so by whoever manages Logos): each check passes
  ``household=`` the household of the agent, person or thing acted on, worked
  out on the server.
* ``"admins"``: something for the whole install that any admin may do: whoever manages Logos, and a household admin
  of any household on it (4 Dec: installing a Logos update). No household to pass; a member is refused.
"""

import json
import os
from dataclasses import dataclass
from functools import wraps
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

ROLE_PERMISSIONS: dict[str, set[str]] = {
    "admin": {
        "manage_users",             # add people
    },
    "user": set(),
}

ROLES: tuple[str, ...] = ("admin", "user")

# v1 roles that no longer exist. Both become plain users: operator loses
# its elevated rights rather than being promoted to admin. The
# collapse_roles_v1 migration in gateway/auth/db.py rewrites stored rows
# the same way; this mapping also covers role claims in tokens issued
# before that migration ran.
_LEGACY_ROLES: dict[str, str] = {
    "operator": "user",
    "viewer":   "user",
}


def normalize_role(role: str | None) -> str:
    """Map any role name to ``admin`` or ``user``; unknown names to ``""``."""
    role = (role or "").strip().lower()
    if role in ROLE_PERMISSIONS:
        return role
    return _LEGACY_ROLES.get(role, "")


def has_permission(role: str, permission: str) -> bool:
    return permission in ROLE_PERMISSIONS.get(normalize_role(role), set())


def get_permissions(role: str) -> list[str]:
    return sorted(ROLE_PERMISSIONS.get(normalize_role(role), set()))


# ── admin capabilities ──────────────────────────────────────────────────────────────────────

LOGOS = "logos"            # the whole install
HOUSEHOLD = "household"    # one household's people and agents
ADMINS = "admins"          # the whole install, by any admin: whoever manages Logos, or any household's admin


@dataclass(frozen=True)
class Capability:
    name: str
    scope: str                          # LOGOS, HOUSEHOLD or ADMINS
    description: str                    # one plain line, for docs/roles.md and the UI
    routes: Tuple[str, ...] = ()        # "METHOD /path" that refuse anyone without it (tested)
    permission: Optional[str] = None    # an older ROLE_PERMISSIONS name it is checked as, if any


_CAPS = (
    # 4 Dec: "household admins should be able to update Logos". Any admin installs what is waiting; going back a
    # version and the update's own log stay with whoever manages Logos (updates_back).
    Capability("updates", ADMINS, "See what is new, install Logos updates, follow one as it runs, and be reminded "
               "when one is ready.",
               ("GET /api/v2/updates", "POST /api/v2/updates")),
    Capability("updates_back", LOGOS, "Go back to an earlier version of Logos, and read an update's full log.",
               ("GET /api/v2/updates/back",)),
    Capability("people", LOGOS, "Invite, set up, remove and restore people; see invitations, sign-in emails and the "
               "people audit log.",
               ("POST /api/v2/people", "GET /api/v2/people/audit", "POST /api/v2/people/{username}/invite",
                "DELETE /api/v2/people/{username}/invite", "POST /api/v2/people/{username}/setup",
                "POST /api/v2/people/{username}/remove", "POST /api/v2/people/{username}/restore", "POST /users"),
               permission="manage_users"),
    # 4 Dec: on a person's page in People (gateway/people_api.py).
    Capability("roles", LOGOS, "Make someone a Logos admin (they manage Logos) or an ordinary member; never the last "
               "Logos admin an ordinary member.",
               ("PUT /api/v2/people/{username}/role",)),
    Capability("password_reset", LOGOS, "Make a one-time link for someone to choose a new password: their old one stops "
               "working, they are signed out everywhere, and they are told who did it.",
               ("POST /api/v2/people/{username}/password-reset",)),
    Capability("households", LOGOS, "Create, change and delete households, move people between them, set up a household "
               "agent, and make a member their household's admin.",
               ("GET /api/v2/households", "POST /api/v2/households", "PUT /api/v2/households/people/{username}",
                "PUT /api/v2/households/{hid}/admins/{username}",
                "POST /api/v2/households/{hid}/agent", "PATCH /api/v2/households/{hid}",
                "DELETE /api/v2/households/{hid}"),
               permission="manage_users"),
    Capability("metrics", LOGOS, "Switch the Prometheus /metrics page on or off and make its token.",
               ("GET /api/v2/metrics", "PUT /api/v2/metrics")),
    Capability("models", LOGOS, "Reload or unload models on the model server, set its hardware, see every "
               "agent's model spend and the power cost, run the weekly model tests and approve a switch they propose, "
               "and switch every agent to another model.",
               ("POST /api/v2/models/local/{action}", "POST /api/v2/models/queue/stop", "GET /api/v2/models/local-cost", "PUT /api/v2/models/local-cost",
                "GET /api/v2/models/pc", "PUT /api/v2/models/pc", "POST /api/v2/models/pc/{action}",
                "GET /api/v2/models/pc/find", "POST /api/v2/models/pc/find", "POST /api/v2/models/pc/try",
                "GET /api/v2/models/pc/here",
                "GET /api/v2/models/testing-ground", "PUT /api/v2/models/testing-ground",
                "POST /api/v2/models/testing-ground/proposal/{action}", "POST /api/v2/models/testing-ground/tonight",
                "POST /api/v2/models/testing-ground/now", "POST /api/v2/models/testing-ground/stop",
                "GET /api/v2/models/testing-ground/results/{name}",
                "GET /api/v2/models/agents-model", "POST /api/v2/models/agents-model",
                "GET /api/v2/models/profiles", "PUT /api/v2/models/profiles/{profile}/fixes/{fix}",
                "GET /api/v2/models/improvement", "PUT /api/v2/models/improvement", "POST /api/v2/models/proposals/{id}",
                "POST /api/v2/models/profiles/{profile}/fixes/{fix}/reprove")),
    Capability("shopify", ADMINS, "Connect the household's own Shopify key (Settings › Shopify) for finding things to buy.",
               ("GET /api/v2/shopify", "PUT /api/v2/shopify", "POST /api/v2/shopify/test", "DELETE /api/v2/shopify")),
    Capability("outlook_app", LOGOS, "Register the Outlook app that everyone's Outlook mailbox connects through.",
               ("PUT /api/v2/mail/outlook-app",)),
    Capability("widgets_admin", LOGOS, "Set up Home widgets, and see the servers, Proxmox, backups, network and "
               "camera widgets and their problems.",
               ("POST /api/v2/widgets/{kind}/test", "PUT /api/v2/widgets/{kind}", "DELETE /api/v2/widgets/{kind}",
                "GET /api/v2/widgets/cameras/snapshot/{camera}")),
    Capability("whats_new_details", LOGOS, "See the technical changes in What's new, not only the household ones."),
    Capability("voice_timings", LOGOS, "See how long each step of a voice command took.",
               ("GET /api/v2/voice/timings",)),
    # 4 Dec: whoever manages Logos only, as the approvers are (homelab_gate.approvers_of: Logos admins); a household
    # admin never answers a homelab request.
    Capability("homelab_approve", LOGOS, "Answer the household agents' homelab requests and what its agents ask to "
               "do through a home connector (as one of their approvers), and see the week's answers. Set up, test and "
               "remove a household's home connectors (Jellyseerr, Docmost, MCP servers on the home network): their "
               "addresses, keys and the Docmost spaces on offer.",
               ("PUT /api/v2/homelab/connectors/{name}", "POST /api/v2/homelab/connectors/{name}/test",
                "DELETE /api/v2/homelab/connectors/{name}", "POST /api/v2/homelab/more",
                "POST /api/v2/homelab/more/{id}/test", "DELETE /api/v2/homelab/more/{id}")),
    # A household's own connectors, for its admin too: see which are set up (never where, nor as whom), choose which
    # of its agents use an MCP server, and take a Docmost space away. Setting one up stays homelab_approve.
    Capability("home_connectors", HOUSEHOLD, "See which home connectors a household has, choose which of its agents use "
               "each MCP server, and take a Docmost space away from one of its agents.",
               ("GET /api/v2/homelab/connectors", "PUT /api/v2/homelab/more/{id}",
                "DELETE /api/v2/homelab/spaces/{agent}/{space}")),
    Capability("health", LOGOS, "See Logos's health checks (backups, model server, disk, agents) in Settings › Health "
               "and run them again, and the nightly backup in Settings › Backups (start it; set its folder, its time and the "
               "nights kept), with what of each agent it has.",
               ("GET /api/v2/health", "POST /api/v2/health/run", "GET /api/v2/backups", "GET /api/v2/backups/agents",
                "POST /api/v2/backups/run", "PUT /api/v2/backups/settings")),
    Capability("permissions_edit", HOUSEHOLD, "Change what each agent of the household may do in Settings › Permissions.",
               ("PUT /api/v2/permissions", "POST /api/v2/permissions/restart", "POST /api/v2/permissions/restart/cancel",
                "POST /api/v2/permissions/discard")),
    Capability("speaker_button", HOUSEHOLD, "Change what the house speaker's button does (the speaker's own household).",
               ("PUT /api/v2/speaker/button",)),
    Capability("house_switches", HOUSEHOLD, "Choose which switches and plugs Logos may turn on and off.",
               ("GET /api/v2/house/switches", "PUT /api/v2/house/switches")),
    Capability("voice_tuning", HOUSEHOLD, "See the household's people's voice-print progress; tune or reset the speaker's "
               "wake words, and switch its tests (Settings › Speaker › Tests) (the speaker's own household).",
               ("POST /api/v2/voice-learn/wake/reset", "GET /api/v2/speaker/tests", "PUT /api/v2/speaker/tests",
                "POST /api/v2/speaker/tests/clips/delete", "GET /api/v2/speaker/tests/test-mode",
                "POST /api/v2/speaker/tests/test-mode", "GET /api/v2/speaker/tests/clips",
                "GET /api/v2/speaker/tests/clips/{id}/audio", "DELETE /api/v2/speaker/tests/clips/{id}",
                "GET /api/v2/voice/speaker-versions")),
    Capability("skills_unshare_any", HOUSEHOLD, "Take any skill shared in the household out of its skills library."),
    Capability("skills_wanted", HOUSEHOLD, "Set aside or close what the household's agents said they had no skill for "
               "(Skills › Wanted)."),
    Capability("skills_store_add", HOUSEHOLD, "Add a skill from the skill store to the household's skills library "
               "(Skills › Store)."),
    Capability("agents_all", HOUSEHOLD, "Open, change, stop and start every agent of the household, read their "
               "timelines and skills, chat with its private agents, read the rules they follow and write the "
               "household's house rules.",
               ("GET /api/v2/households/{hid}/rules", "PUT /api/v2/households/{hid}/rules")),
    Capability("household_routines", HOUSEHOLD, "Change the household agent's routines: switch them on or off, change "
               "their times and what they do, add and delete them. Its other people see them, read only."),
    Capability("sites_all", HOUSEHOLD, "See and take back the websites every agent of the household was allowed."),
    Capability("advisor_budgets", HOUSEHOLD, "See a household member's Claude Advisor spending (figures only, never "
               "questions or answers) and raise or reset their budget."),
    Capability("people_view", HOUSEHOLD, "Open the Household page for the household: its people, the agents they use, "
               "and each one's page.",
               ("GET /api/v2/people", "GET /api/v2/people/{username}")),
    Capability("household_admins", HOUSEHOLD, "Make a person of the household its household admin, or no longer, from "
               "their page in Household.",
               ("PUT /api/v2/people/{username}/household-admin",)),

)

ADMIN: dict[str, Capability] = {c.name: c for c in _CAPS}


def _role_of(user: Any) -> str:
    if isinstance(user, Mapping):
        return str(user.get("role") or "")
    return str(user or "")


def is_logos_admin(user: Any) -> bool:
    """Whoever manages Logos: the ``admin`` role. They are a household admin of every household too."""
    return _role_of(user) == "admin"


_HH_CACHE: dict = {}


def _households_file() -> Optional[dict]:
    """The households file (gateway/households.py), read again only when it changed."""
    from gateway import households as hh
    p = hh.path(os.environ)
    try:
        st = p.stat()
        key = (str(p), st.st_ino, st.st_mtime_ns, st.st_size)     # each save is a new file (os.replace)
    except OSError:
        return None
    if _HH_CACHE.get("key") != key:
        _HH_CACHE.update(key=key, data=hh.read(os.environ))
    return _HH_CACHE.get("data")


def _username_of(user: Any) -> str:
    if not isinstance(user, Mapping):
        return ""
    name = str(user.get("username") or "")
    if not name:
        uid = str(user.get("sub") or user.get("id") or "")
        if uid:
            try:
                from gateway.auth import db as auth_db
                name = str((auth_db.get_user_by_id(uid) or {}).get("username") or "")
            except Exception:
                name = ""
    return name.lower()


def household_admin_of(user: Any) -> List[str]:
    """The households this person was made a household admin of (listed with each household in the households
    file). Whoever manages Logos is one of every household's without being listed: see :func:`admin_households`."""
    if is_logos_admin(user):
        return []
    from gateway import households as hh
    return hh.admin_households(_households_file(), _username_of(user))


def admin_households(user: Any) -> Optional[List[str]]:
    """The households this person manages: None for whoever manages Logos (every one), else their own list."""
    return None if is_logos_admin(user) else household_admin_of(user)


def is_admin(user: Any, capability: Optional[str] = None, household: Optional[str] = None) -> bool:
    """Whether ``user`` (a user or token dict with a ``role``, or a role name) has this admin capability.

    * No capability: whether they manage Logos (to show "Manages Logos" next to someone).
    * A ``logos`` capability: only whoever manages Logos.
    * An ``admins`` capability: whoever manages Logos, or a household admin of any household (``household`` is not
      looked at).
    * A ``household`` capability: whoever manages Logos, or a household admin of ``household``, the household of the
      agent, person or thing being acted on, worked out on the server (never what the browser said alone). With no
      household given, only whoever manages Logos.

    An unknown capability name is a bug, so it raises rather than quietly refusing everyone."""
    if capability is not None and capability not in ADMIN:
        raise KeyError(f"unknown admin capability: {capability}")
    if is_logos_admin(user):
        return True
    if capability is not None and ADMIN[capability].scope == ADMINS:
        return bool(household_admin_of(user))
    if capability is None or ADMIN[capability].scope != HOUSEHOLD or not household:
        return False
    return str(household) in household_admin_of(user)


def is_admin_anywhere(user: Any, capability: str) -> bool:
    """Whether this person has the capability for at least one household (the gate before a handler that then
    checks the household it acts on)."""
    if capability not in ADMIN:
        raise KeyError(f"unknown admin capability: {capability}")
    if is_logos_admin(user):
        return True
    return ADMIN[capability].scope in (HOUSEHOLD, ADMINS) and bool(household_admin_of(user))


def admin_capabilities(user: Any) -> list[str]:
    """The capability names this user has everywhere (for GET /api/v2/me), in registry order: every one for whoever
    manages Logos, none for anyone else (a household admin's are in :func:`household_capabilities`, the ``admins``
    ones too: the dashboard reads "has any of these" as "manages Logos")."""
    return list(ADMIN) if is_logos_admin(user) else []


def household_capabilities(user: Any) -> Dict[str, List[str]]:
    """``{household id: [capability, ...]}`` for a household admin (GET /api/v2/me); empty for anyone else, and for
    whoever manages Logos (who has every one everywhere). The ``admins`` capabilities (any household's admin has
    them) are listed with each household."""
    return {hid: [name for name, c in ADMIN.items() if c.scope in (HOUSEHOLD, ADMINS)]
            for hid in household_admin_of(user)}


_UNSET = object()


def _signed_in(request: Any) -> Mapping[str, Any]:
    """Who is asking, as the dashboard's handlers see them (gateway/dashboard_api.py ``_user``: the login
    token's role, else the account's)."""
    from gateway import dashboard_api
    return dashboard_api._user(request)


def require_admin(capability: str, *, status: int = 403, body: object = _UNSET,
                  who: Optional[Callable[[Any], Mapping[str, Any]]] = None,
                  household: Optional[Callable[[Any], Any]] = None):
    """Decorator factory for an aiohttp handler: refuse anyone without this admin capability, before the
    handler runs. Use it on the handler's ``def`` so the check goes wherever the handler goes.

    The refusal keeps the shape each handler gave before it used this: by default ``{"error": "forbidden"}``
    with 403 (``{"error": "forbidden", "requires": <permission>}`` for a capability checked as an older
    ROLE_PERMISSIONS name); ``body=None`` for a bare aiohttp error with no JSON; ``status=404`` where the page
    pretends there is nothing there. (No session never gets this far: auth_middleware answers 401.) ``who``:
    the module's own way of finding the signed-in person, when it has one. The wrapper carries ``admin_capability`` (functools.wraps passes it on
    to outer decorators), so tests can find every admin-only route.

    A ``household`` capability: ``household(request)`` (a function, or a coroutine function) gives the household the
    request acts on, worked out on the server, and the check is :func:`is_admin` for it. Without one, this lets through
    whoever is a household admin anywhere, and the handler itself must check the household it acts on
    (``wrapper.admin_household`` says which: "route" or "handler"; the tests call each such route as a household admin
    of another household)."""
    if capability not in ADMIN:
        raise KeyError(f"unknown admin capability: {capability}")
    cap = ADMIN[capability]
    if household is not None and cap.scope != HOUSEHOLD:
        raise ValueError(f"{capability} is not a household capability")
    if body is _UNSET:
        body = {"error": "forbidden", "requires": cap.permission} if cap.permission else {"error": "forbidden"}

    def decorator(handler):
        @wraps(handler)
        async def wrapper(request: Any) -> Any:
            from aiohttp import web
            user = (who or _signed_in)(request)
            if cap.scope != HOUSEHOLD:
                ok = is_admin(user, capability)                 # logos: who manages Logos; admins: any admin
            elif is_logos_admin(user):
                ok = True
            elif household is not None:
                hid = household(request)
                if hasattr(hid, "__await__"):
                    hid = await hid
                ok = is_admin(user, capability, household=hid)
            else:
                ok = is_admin_anywhere(user, capability)
            if ok:
                return await handler(request)
            exc = web.HTTPNotFound if status == 404 else web.HTTPForbidden
            if body is None:
                raise exc()
            raise exc(text=json.dumps(body, separators=(",", ":")), content_type="application/json")
        wrapper.admin_capability = capability
        if cap.scope == HOUSEHOLD:
            wrapper.admin_household = "route" if household is not None else "handler"
        return wrapper
    return decorator
