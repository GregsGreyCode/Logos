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
  (permissions, the speaker button, voice tuning, ...). Today also only
  whoever manages Logos; the tag is there so a per-household admin role can
  later be given these for its own household, without touching the handlers'
  callers beyond passing the household.
"""

import json
from dataclasses import dataclass
from functools import wraps
from typing import Any, Callable, Mapping, Optional, Tuple

ROLE_PERMISSIONS: dict[str, set[str]] = {
    "admin": {
        "manage_platform",          # wipe and re-run setup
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


@dataclass(frozen=True)
class Capability:
    name: str
    scope: str                          # LOGOS or HOUSEHOLD
    description: str                    # one plain line, for docs/roles.md and the UI
    routes: Tuple[str, ...] = ()        # "METHOD /path" that refuse anyone without it (tested)
    permission: Optional[str] = None    # an older ROLE_PERMISSIONS name it is checked as, if any


_CAPS = (
    Capability("updates", LOGOS, "Install Logos updates, go back a version, and be reminded when one is ready.",
               ("GET /api/v2/updates", "GET /api/v2/updates/back", "POST /api/v2/updates")),
    Capability("setup_wipe", LOGOS, "Wipe this Logos's setup and run it again.",
               ("POST /api/setup/wipe",), permission="manage_platform"),
    Capability("people", LOGOS, "Invite, set up, remove and restore people; see invitations and the people audit log.",
               ("POST /api/v2/people", "GET /api/v2/people/audit", "POST /api/v2/people/{username}/invite",
                "DELETE /api/v2/people/{username}/invite", "POST /api/v2/people/{username}/setup",
                "POST /api/v2/people/{username}/remove", "POST /api/v2/people/{username}/restore", "POST /users"),
               permission="manage_users"),
    Capability("households", LOGOS, "Create, change and delete households, move people between them, set up a household agent.",
               ("GET /api/v2/households", "POST /api/v2/households", "PUT /api/v2/households/people/{username}",
                "POST /api/v2/households/{hid}/agent", "PATCH /api/v2/households/{hid}",
                "DELETE /api/v2/households/{hid}"),
               permission="manage_users"),
    Capability("metrics", LOGOS, "Switch the Prometheus /metrics page on or off and make its token.",
               ("GET /api/v2/metrics", "PUT /api/v2/metrics")),
    Capability("models", LOGOS, "Reload or unload models on the model server, set its hardware, and see every "
               "agent's model spend and the power cost.",
               ("POST /api/v2/models/local/{action}", "GET /api/v2/models/local-cost", "PUT /api/v2/models/local-cost")),
    Capability("outlook_app", LOGOS, "Register the Outlook app that everyone's Outlook mailbox connects through.",
               ("PUT /api/v2/mail/outlook-app",)),
    Capability("widgets_admin", LOGOS, "Set up Home widgets, and see the servers, Proxmox, backups, network and "
               "camera widgets and their problems.",
               ("POST /api/v2/widgets/{kind}/test", "PUT /api/v2/widgets/{kind}", "DELETE /api/v2/widgets/{kind}",
                "GET /api/v2/widgets/cameras/snapshot/{camera}")),
    Capability("whats_new_details", LOGOS, "See the technical changes in What's new, not only the household ones."),
    Capability("voice_timings", LOGOS, "See how long each step of a voice command took.",
               ("GET /api/v2/voice/timings",)),
    Capability("permissions_edit", HOUSEHOLD, "Change what each agent may do in Settings › Permissions, for every household.",
               ("PUT /api/v2/permissions",)),
    Capability("speaker_button", HOUSEHOLD, "Change what the household speaker's button does.",
               ("PUT /api/v2/speaker/button",)),
    Capability("voice_tuning", HOUSEHOLD, "See everyone's voice-print progress and tune or reset the wake words.",
               ("POST /api/v2/voice-learn/wake/reset",)),
    Capability("skills_unshare_any", HOUSEHOLD, "Take any skill out of the household's skills library."),
    Capability("agents_all", HOUSEHOLD, "Open, change, stop and start every agent, read every agent's timeline and "
               "skills, and chat with private agents."),
    Capability("sites_all", HOUSEHOLD, "See and take back the websites every agent was allowed."),
    Capability("advisor_budgets", HOUSEHOLD, "Read another person's Claude Advisor log and raise or reset their budget."),
    Capability("homelab_approve", HOUSEHOLD, "Answer the household agent's homelab requests (as one of their approvers) "
               "and see the week's answers."),
)

ADMIN: dict[str, Capability] = {c.name: c for c in _CAPS}


def _role_of(user: Any) -> str:
    if isinstance(user, Mapping):
        return str(user.get("role") or "")
    return str(user or "")


def is_admin(user: Any, capability: Optional[str] = None) -> bool:
    """Whether ``user`` (a user or token dict with a ``role``, or a role name) has this admin capability;
    with no capability, whether they are an admin at all (to show "Manages Logos" next to someone).
    An unknown capability name is a bug, so it raises rather than quietly refusing everyone.

    For a later per-household admin role: ``household`` capabilities will also take the household the
    check is about; today an admin has every capability and a member none."""
    if capability is not None and capability not in ADMIN:
        raise KeyError(f"unknown admin capability: {capability}")
    return _role_of(user) == "admin"


def admin_capabilities(user: Any) -> list[str]:
    """The capability names this user has (for GET /api/v2/me), in registry order."""
    return [name for name in ADMIN if is_admin(user, name)]


_UNSET = object()


def _signed_in(request: Any) -> Mapping[str, Any]:
    """Who is asking, as the dashboard's handlers see them (gateway/dashboard_api.py ``_user``: the login
    token's role, else the account's)."""
    from gateway import dashboard_api
    return dashboard_api._user(request)


def require_admin(capability: str, *, status: int = 403, body: object = _UNSET,
                  who: Optional[Callable[[Any], Mapping[str, Any]]] = None):
    """Decorator factory for an aiohttp handler: refuse anyone without this admin capability, before the
    handler runs. Use it on the handler's ``def`` so the check goes wherever the handler goes.

    The refusal keeps the shape each handler gave before it used this: by default ``{"error": "forbidden"}``
    with 403 (``{"error": "forbidden", "requires": <permission>}`` for a capability checked as an older
    ROLE_PERMISSIONS name); ``body=None`` for a bare aiohttp error with no JSON; ``status=404`` where the page
    pretends there is nothing there. (No session never gets this far: auth_middleware answers 401.) ``who``:
    the module's own way of finding the signed-in person, when it has one. The wrapper carries ``admin_capability`` (functools.wraps passes it on
    to outer decorators), so tests can find every admin-only route."""
    if capability not in ADMIN:
        raise KeyError(f"unknown admin capability: {capability}")
    cap = ADMIN[capability]
    if body is _UNSET:
        body = {"error": "forbidden", "requires": cap.permission} if cap.permission else {"error": "forbidden"}

    def decorator(handler):
        @wraps(handler)
        async def wrapper(request: Any) -> Any:
            from aiohttp import web
            user = (who or _signed_in)(request)
            if is_admin(user, capability):
                return await handler(request)
            exc = web.HTTPNotFound if status == 404 else web.HTTPForbidden
            if body is None:
                raise exc()
            raise exc(text=json.dumps(body, separators=(",", ":")), content_type="application/json")
        wrapper.admin_capability = capability
        return wrapper
    return decorator
