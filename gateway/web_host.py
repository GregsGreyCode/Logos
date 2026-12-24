"""The web reader's two containers (story W1): a private SearXNG and the reader in front of it.

``logos-searxng`` asks the search engines (Google, Yahoo, DuckDuckGo and Brave; GitHub,
Stack Overflow and MDN for code; Bing News, DuckDuckGo News and Wikinews for news); nothing reaches it but the reader, over the
private Docker network ``logos-web``. ``logos-reader`` (:mod:`gateway.web_service`) is the
only thing agents talk to: an MCP server on the Docker bridge, one token per agent, with the
privacy filter in front of every query.

Only person agents get it (``web: {enabled: true}`` in their definition). The household agent
never does, whatever its definition says (decided 19 Nov).

Daily changes (story DC1): agents with ``changes: {enabled: true}`` (the household agent) get a
separate token that opens only ``GET /changes/...`` on the REST port, never search. The reader
asks GitHub with the read-only token in ``~/.config/logos/github-changes-token`` (copied into
its own volume, mode 0600) and reads which commit this machine runs from the checkout's
``.git``, mounted read-only.

Feature requests (story FR1): with ``~/.config/logos/docmost`` (``DOCMOST_EMAIL``,
``DOCMOST_PASSWORD``, ``DOCMOST_URL``, ``DOCMOST_REQUESTS_PAGE``; mode 0600) every agent of the
reader gets ``file_request``, which adds an entry to that page. The login is copied into the
reader's volume and never enters a sandbox.

The homelab docs (story DM1): with ``DOCMOST_READ_ROOTS`` in that same file (page ids, comma
separated: the HomeLab page and a person's guide) every agent of the reader gets ``search_docs``,
``read_doc`` and ``list_docs``, read-only, over those pages and the pages under them.

The changelog kept for good: with ``DOCMOST_CHANGELOG_PAGE`` (or, without it, a page "Changelog"
found or made next to ``DOCMOST_BACKLOG_PAGE``, else next to the requests page) the household
agent's ``changes-check`` hands each day's post to ``POST /changelog`` and the reader puts it in
Docmost (:mod:`changelog_book`, mounted next to the service). The page id it found is remembered
in the names volume (``changelog.json``); nothing is written to ``~/.config``.

Things to buy (12 Dec): the reader's ``find_product`` asks Shopify (:mod:`gateway.shopify_agent`, mounted next to the
service). Anonymous Shop MCP needs nothing; with ``~/.config/logos/shopify`` (``SHOPIFY_CLIENT_ID``,
``SHOPIFY_CLIENT_SECRET``, ``SHOPIFY_AGENT_PROFILE``; mode 0600) it uses the household's own Catalog key, copied into the
reader's volume like the Docmost login. The gateway reaches the reader's offers with the token in
``shop-offers-token`` (made here, mode 0600).

Reading a page (story W2): the same agents get ``read_page``. The reader fetches the page itself
(public addresses and web ports only), keeps its readable text for an hour, and has the local
model answer the agent's question from it, through the model guard (:func:`page_reader`), never
the model gateway.

The private names the filter refuses come from three places, gathered on every ``up``:
the people's and agents' own names, the titles of the pages in each brain's ``people/``
folder, the names the agents added (``add_private_name``, kept in the ``logos-reader-names``
volume), and ``~/.config/logos/home-names.txt`` (one name per line; a line starting with
``=`` is matched only as written, for names that are also words, like ``=Rose``).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

from gateway import model_gateway

NETWORK = "logos-web"
SEARXNG = "logos-searxng"
SEARXNG_VOLUME = "logos-searxng"
SEARXNG_IMAGE = "searxng/searxng@sha256:ffad724acd87b8dd312328d18da88ddd42e5c4b1d23231594662620053c13cae"  # 2026.11.5
SEARXNG_UID = "977:977"
READER = "logos-reader"
READER_VOLUME = "logos-reader"
NAMES_VOLUME = "logos-reader-names"      # names the agents added (add_private_name); the only writable place
READER_IMAGE = "python@sha256:c5ba3deef00c7758561a0f03c26f44f10589263d40e732b8748e0d1f38f6dd89"  # 3.12-alpine
SERVICE_FILE = Path(__file__).with_name("web_service.py")
BOOK_FILE = Path(__file__).resolve().parents[1] / "infra" / "agent-jobs" / "changelog_book.py"   # the changelog's pages
SHOP_FILE = Path(__file__).with_name("shopify_agent.py")     # everything about Shopify, mounted next to the service
PORT = 8096
WEATHER_PORT = 8097                      # GET /weather for the morning briefing (plain REST, same tokens)
TOKEN_ENV = "LOGOS_WEB_TOKEN"
WEATHER_ENV = "LOGOS_WEATHER_URL"
CHANGES_TOKEN_ENV = "LOGOS_CHANGES_TOKEN"
CHANGES_ENV = "LOGOS_CHANGES_URL"
ATTACH_ENV = "LOGOS_ATTACH_URL"                 # POST /attachment: pictures for file_request, from the vault plugin
DOCMOST_FILE = "docmost"                     # in ~/.config/logos: the reader's own Docmost login and page
GITHUB_TOKEN_FILE = "github-changes-token"   # in ~/.config/logos; read-only, Logos + homelab-infra only
# What /changes can report. live_git: the checkout this machine runs, to mark PRs live or not.
# Logos lists its direct commits too (30 Nov: changes go straight onto v2 without a PR since 23 Nov).
REPOS = {"logos": {"repo": "GregsGreyCode/Logos", "branch": "v2", "live_git": "/repo-git", "commits": True},
         "homelab": {"repo": "GregsGreyCode/homelab-infra", "branch": "main", "commits": True}}
SHOPIFY_FILE = "shopify"                     # in ~/.config/logos: the household's own Catalog key (optional; docs/shopping.md)
SHOP_TOKEN_FILE = "shop-offers-token"        # in ~/.config/logos: the gateway's Bearer for GET /offer/<id> on the reader
LOCATION_FILE = "location"               # ~/.config/logos/location: "51.5, -0.1" (rounded to 0.1 when used),
                                         # and optionally "country GB" (the weather tool's preferred country)

NAMES_TEMPLATE = """# Names that must never leave the house in a web search (or, later, a question to the advisor).
# One per line. People's and agents' names and the pages in each brain's people/ folder are
# added by themselves; put here anyone else: family, friends, children, pets, employers,
# schools, your street and town. A line starting with = is matched only exactly as written,
# for names that are also everyday words (=Rose, =Bill).
# A line starting with + is someone the whole household knows (family, a pet, close friends): they
# also get a page in the household brain's people/ folder, so every agent knows who they are
# (+Juniper, +=Rose). Lines without + stay on this list only.
"""

SETTINGS = """# Written by gateway/web_host.py. SearXNG for the Logos web reader: JSON only, no limiter
# (nothing but the reader reaches it), and only the engines below.
use_default_settings:
  engines:
    keep_only: [google, google cse, yahoo, duckduckgo, brave, wikipedia, github, stackoverflow, mdn,
                bing news, duckduckgo news, wikinews]
# Several engines for each kind, because each of them refuses automated searches at times. Not Bing's
# web search: when it refuses, it answers with pages about something else instead of an error.
engines:                     # Google and Yahoo are off in SearXNG's defaults; this release has no Startpage
  - name: google
    disabled: false
  - name: yahoo
    disabled: false
general:
  instance_name: logos
  enable_metrics: false
server:
  secret_key: "{secret}"
  limiter: false
  public_instance: false
  image_proxy: false
search:
  safe_search: 1
  formats: [json]
outgoing:
  request_timeout: 4.0
  max_request_timeout: 8.0
"""


class WebError(Exception):
    pass


def uses_web(agent: Mapping[str, Any]) -> bool:
    """Person agents that ask for it. Never the household agent."""
    return bool((agent.get("web") or {}).get("enabled")) and agent.get("role") != "household"


def uses_changes(agent: Mapping[str, Any]) -> bool:
    """Agents that post the daily changes (the household agent)."""
    return bool((agent.get("changes") or {}).get("enabled"))


def parse_env(text: str) -> dict:
    return dict(l.strip().split("=", 1) for l in text.splitlines() if "=" in l and not l.strip().startswith("#"))


def person_for(agent: Mapping[str, Any], name: str) -> str:
    """Who a request comes from: "Alex" for Alex's agent, "the household chat" for the household agent."""
    if agent.get("role") == "household":
        return "the household chat"
    shown = re.sub(r"(?i)['’]s agent$", "", str(agent.get("display_name") or "")).strip()
    return shown or name


def config_dir(env: Mapping[str, str]) -> Path:
    base = env.get("XDG_CONFIG_HOME") or str(Path(env.get("HOME") or os.path.expanduser("~")) / ".config")
    return Path(base) / "logos"


def parse_location(text: str) -> Optional[dict]:
    """``location`` file -> {"lat", "lon"} rounded to 0.1 degree (about 10 km), or None."""
    for line in text.splitlines():
        line = line.split("#", 1)[0].replace(",", " ").split()
        if line and line[0].rstrip(":=").lower() == "country":
            continue
        if len(line) == 2:
            try:
                lat, lon = float(line[0]), float(line[1])
            except ValueError:
                return None
            if -90 <= lat <= 90 and -180 <= lon <= 180:
                return {"lat": round(lat, 1), "lon": round(lon, 1)}
            return None
    return None


def parse_country(text: str) -> str:
    """The ``country GB`` line of the ``location`` file: the country the weather tool prefers when
    a place name is ambiguous (two letters, ISO 3166). "" when there is none."""
    for line in text.splitlines():
        m = re.fullmatch(r"\s*country\s*[:=]?\s*([A-Za-z]{2})\s*", line.split("#", 1)[0])
        if m:
            return m.group(1).upper()
    return ""


def parse_names(text: str) -> Tuple[List[str], List[str]]:
    """``home-names.txt`` -> (names matched however written, names matched only as written)."""
    names, exact = [], []
    for line in text.splitlines():
        line = line.strip().lstrip("+").strip()
        if not line or line.startswith("#"):
            continue
        (exact if line.startswith("=") else names).append(line.lstrip("=").strip())
    return [n for n in names if n], [n for n in exact if n]


def shared_names(text: str) -> List[str]:
    """The ``+`` lines of ``home-names.txt``: people the whole household knows (21 Nov)."""
    out = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("+"):
            name = line.lstrip("+").strip().lstrip("=").strip()
            if name and name not in out:
                out.append(name)
    return out


#: Names known automatically (Settings › Household words) that are private: a person's, an agent's or the name it
#: wakes to, whose birthday or anniversary. Not "place": a calendar's places are mostly towns, shops and venues
#: ("Paris", "Tesco"), which ordinary searches need; a private address is caught by the postcode pattern and
#: home-names.txt (the household's own list of private places).
PRIVATE_NAME_FROM = ("person", "agent", "birthday", "anniversary")


def household_names(runtime: Any, gather: Optional[Any] = None) -> Tuple[List[str], List[str]]:
    """The private names among Settings › Household words: ``(names, capital_only)`` for the web reader's filter.

    * Saved words: a word the household typed in is a name speech-to-text gets wrong (a person, a pet, a place
      of their own), so it is private, unless it is a common English or French word ("Home", "Rose"), which
      must not block ordinary searches. Their "heard as" are what speech-to-text writes instead: ordinary
      words, never private.
    * Names known automatically, from :data:`PRIVATE_NAME_FROM` only, without those the household left out. A
      name that is also a common word (a person called Grace) counts only with its capital, as ``=Rose`` in
      home-names.txt.

    Several households (4 Dec): each has its own list (household_words.path), and the filter is one for the whole
    install, so it takes every household's: a name private to any household never leaves the house. A name known
    automatically is left out only when every household it comes from left it out.

    Blocking (it reads the calendars, as Settings does); ([], []) on any trouble."""
    from gateway import household_words as hw
    names: List[str] = []
    exact: List[str] = []
    try:
        env = getattr(runtime, "env", None) or os.environ
        from gateway import household_words_api as hwa
        try:
            agents = {n: runtime.load(n) for n in runtime.defined()}
            homes = hwa.household_ids(env, agents) if hwa._walls(hwa._where(env, agents)) else []
        except Exception:
            homes = []
        excluded: Dict[Optional[str], set] = {}
        for hid in homes or [None]:
            file = hw.path(env, hid)
            for e in hw.load(file):
                if not hw.is_common(e["word"]) and e["word"] not in names:
                    names.append(e["word"])
            excluded[hid] = {hw._key(x) for x in hw.load_excluded(file)}
        if gather is None:
            gather = hwa.gather
        for rec in gather(runtime):
            name = str(rec.get("name") or "")
            if rec.get("from") not in PRIVATE_NAME_FROM or not name:
                continue
            # the households it comes from (everyone's, or none known: every household's list must leave it out)
            of = ([h for h in rec.get("homes") or [] if h in excluded] or list(excluded)) if homes else [None]
            if all(hw._key(name) in excluded[h] for h in of):
                continue
            (exact if hw.is_common(name) else names).append(name)
    except Exception as e:
        print(f"web reader: the household words could not be read ({type(e).__name__})")
    return names, exact


def household_brains(agents: Mapping[str, Mapping[str, Any]]) -> List[str]:
    """The agents whose brain the household's lists are read from: never a test agent's (``role: test``, the
    evals' bench). 16 Dec: reading the bench's people/ folder here, at every deploy and agent start, started the
    dashboard's brain reader for it (gateway/brain_reader.py, up half an hour after each use); it held the bench's
    brain volume, so the evals could not remove it and a fresh bench met an earlier run's notes."""
    return [n for n, a in agents.items() if (a or {}).get("role") != "test"]


def own_names(agents: Mapping[str, Mapping[str, Any]]) -> List[str]:
    """The agents' names and the people they belong to: "alex", "Alex", "Zoë", "household" is not one."""
    out = []
    for name, a in agents.items():
        if a.get("role") == "household":
            continue
        out.append(name)
        shown = re.sub(r"(?i)['’]s agent$", "", str(a.get("display_name") or "")).strip()
        if shown and shown.lower() != "household":
            out.append(shown)
        person = (a.get("calendar") or {}).get("person")
        if person:
            out.append(person)
    return out


def page_reader(agents: Mapping[str, Mapping[str, Any]], bind: str) -> dict:
    """Story W2: how the reader summarises a page it read. Only ever the local model (the brain stays
    local): the model guard in front of the house's model server when the agents go through the model
    gateway, else the model server itself. Never the gateway, which could reach a paid provider.
    ``never``: the agents that never read pages (the household agent), refused by the reader too."""
    never = sorted(n for n, a in agents.items() if a.get("role") == "household")
    for name in sorted(agents):
        a = agents[name]
        m = a.get("model") or {}
        url = model_gateway.local_chat_url(m, bind) if uses_web(a) else ""
        if not url:
            continue
        return {"model": str(m["default"]), "model_url": url, "never": never}
    return {"model": "", "model_url": "", "never": never}


def _permission_table():
    """gateway/permission_table.py, as ``gateway.permission_table`` or loaded by path beside this file."""
    try:
        from gateway import permission_table as pt
    except ImportError:
        import importlib.util
        import sys
        pt = sys.modules.get("logos_permission_table")
        if pt is None:
            spec = importlib.util.spec_from_file_location("logos_permission_table",
                                                          Path(__file__).with_name("permission_table.py"))
            pt = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = pt
            spec.loader.exec_module(pt)
    return pt


def table_tables_off(env: Optional[Mapping[str, str]]) -> List[str]:
    """The agents whose "Restaurant booking links" the household admin turned off (like :func:`table_web_off`)."""
    if env is None:
        return []
    try:
        return _permission_table().tables_off(env)
    except Exception:
        return []


def table_shopping_off(env: Optional[Mapping[str, str]]) -> List[str]:
    """The agents whose "Finding things to buy" the household admin turned off (like :func:`table_tables_off`)."""
    if env is None:
        return []
    try:
        return _permission_table().shopping_off(env)
    except Exception:
        return []


def table_web_off(env: Optional[Mapping[str, str]]) -> List[str]:
    """The agents whose "Search and read the web" the household admin turned off (Settings › Permissions; [] with
    none, or when the tables cannot be read). This file is also loaded by path, so gateway/permission_table.py is
    found beside it when ``gateway`` is not importable."""
    if env is None:
        return []
    try:
        try:
            from gateway import permission_table as pt
        except ImportError:
            import importlib.util
            import sys
            pt = sys.modules.get("logos_permission_table")
            if pt is None:
                spec = importlib.util.spec_from_file_location("logos_permission_table",
                                                              Path(__file__).with_name("permission_table.py"))
                pt = importlib.util.module_from_spec(spec)
                sys.modules[spec.name] = pt
                spec.loader.exec_module(pt)
        return pt.web_off(env)
    except Exception:
        return []


def reader_config(agents: Mapping[str, Mapping[str, Any]], tokens: Mapping[str, str],
                  names: List[str], exact: List[str], place: Optional[dict] = None,
                  changes_tokens: Optional[Mapping[str, str]] = None, docmost: Optional[Mapping[str, str]] = None,
                  country: str = "", pages: Optional[dict] = None, web_off: Optional[List[str]] = None,
                  tables_off: Optional[List[str]] = None, shopping_off: Optional[List[str]] = None,
                  shop_token: str = "") -> dict:
    """``web_off``: agents whose search and pages the household admin turned off (the permissions table): their entry
    says ``"web": "none"`` and the reader refuses those two tools. With none, the config is exactly what it was."""
    config = {"searxng": f"http://{SEARXNG}:8080",
              "agents": {n: {"token": tokens[n]} for n in sorted(agents) if uses_web(agents[n]) and tokens.get(n)},
              "names": sorted(set(names)), "capital_only": sorted(set(exact))}
    for n in web_off or []:
        if n in config["agents"]:
            config["agents"][n]["web"] = "none"
    for n in tables_off or []:
        if n in config["agents"]:
            config["agents"][n]["tables"] = "none"
    for n in shopping_off or []:
        if n in config["agents"]:
            config["agents"][n]["shopping"] = "none"
    if shop_token and config["agents"]:
        config["shop"] = {"token": shop_token}
    if pages is not None and config["agents"]:
        config["pages"] = pages
    if place:
        config["weather"] = place
    if country:
        config["country"] = country
    changes = {n: {"token": t} for n, t in sorted((changes_tokens or {}).items())
               if t and n in agents and uses_changes(agents[n])}
    if changes:
        config["changes"] = {"agents": changes, "repos": REPOS}
    if docmost and docmost.get("DOCMOST_URL") and docmost.get("DOCMOST_REQUESTS_PAGE"):
        config["requests"] = {"url": docmost["DOCMOST_URL"], "page": docmost["DOCMOST_REQUESTS_PAGE"],
                              "people": {n: person_for(agents[n], n) for n in sorted(agents)
                                         if uses_web(agents[n]) or uses_changes(agents[n])}}
    roots = [r.strip() for r in (docmost or {}).get("DOCMOST_READ_ROOTS", "").split(",") if r.strip()]
    if docmost and docmost.get("DOCMOST_URL") and roots:
        config["docs"] = {"url": docmost["DOCMOST_URL"], "roots": roots}
    beside = (docmost or {}).get("DOCMOST_BACKLOG_PAGE") or (docmost or {}).get("DOCMOST_REQUESTS_PAGE") or ""
    page = (docmost or {}).get("DOCMOST_CHANGELOG_PAGE") or ""
    if changes and docmost and docmost.get("DOCMOST_URL") and (page or beside):
        config["changelog"] = {"url": docmost["DOCMOST_URL"], "page": page, "beside": beside}
    return config


class WebHost:
    """``runtime`` is an :class:`~gateway.agent_runtime.AgentRuntime`."""

    def __init__(self, runtime: Any):
        self.rt = runtime

    def bind_address(self) -> str:
        out = self.rt.run(["docker", "network", "inspect", "bridge", "-f",
                           "{{(index .IPAM.Config 0).Gateway}}"], check=False).strip()
        return out or "172.17.0.1"

    def url(self) -> str:
        return f"http://{self.bind_address()}:{PORT}/mcp"

    def weather_url(self) -> str:
        return f"http://{self.bind_address()}:{WEATHER_PORT}/weather"

    def offers_url(self) -> str:
        """Where the gateway reads an offer (``/<id>``) and asks for its checkout (``/<id>/checkout``)."""
        return f"http://{self.bind_address()}:{WEATHER_PORT}/offer"

    def shop_token(self) -> str:
        path = config_dir(self.rt.env) / SHOP_TOKEN_FILE
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            old = os.umask(0o077)
            try:
                path.write_text(secrets.token_hex(24))
            finally:
                os.umask(old)
            path.chmod(0o600)
        return path.read_text().strip()

    def shopify_key(self) -> str:
        """The household's own ``shopify`` file as written (KEY=VALUE lines), or "" with none."""
        path = config_dir(self.rt.env) / SHOPIFY_FILE
        return path.read_text() if path.exists() else ""

    def attach_url(self) -> str:
        return f"http://{self.bind_address()}:{WEATHER_PORT}/attachment"

    def changes_url(self) -> str:
        return f"http://{self.bind_address()}:{WEATHER_PORT}/changes"

    def docmost(self) -> dict:
        path = config_dir(self.rt.env) / DOCMOST_FILE
        return parse_env(path.read_text()) if path.exists() else {}

    def github_token(self) -> str:
        path = config_dir(self.rt.env) / GITHUB_TOKEN_FILE
        return path.read_text().strip() if path.exists() else ""

    def place(self) -> Optional[dict]:
        path = config_dir(self.rt.env) / LOCATION_FILE
        return parse_location(path.read_text()) if path.exists() else None

    def country(self) -> str:
        path = config_dir(self.rt.env) / LOCATION_FILE
        return parse_country(path.read_text()) if path.exists() else ""

    def token_for(self, name: str, env: str = TOKEN_ENV) -> str:
        if hasattr(self.rt, "secret"):           # E7: the host store first (gateway/agent_secrets.py)
            return self.rt.secret(name, env)
        for line in self.rt.get(f"logos-home-{name}", ".env").splitlines():
            if line.startswith(env + "="):
                return line.split("=", 1)[1].strip()
        return ""

    def _label(self, container: str) -> str:
        return self.rt.run(["docker", "inspect", container, "-f", '{{index .Config.Labels "logos.web.stamp"}}'],
                           check=False).strip()

    def _running(self, container: str) -> bool:
        return container in self.rt.run(["docker", "ps", "--filter", f"name=^{container}$", "--format", "{{.Names}}"],
                                        check=False).split()

    def _write_volume(self, volume: str, name: str, text: str, owner: str) -> None:
        if self.rt.runner.run(["docker", "volume", "inspect", volume]).returncode != 0:
            self.rt.run(["docker", "volume", "create", volume])
        self.rt.run(["docker", "run", "--rm", "-i", "--network", "none", "-v", f"{volume}:/v", "alpine:3", "sh", "-c",
                     f"cat > /v/{name} && chown -R {owner} /v && chmod 0600 /v/{name}"], input=text)

    def _secret(self) -> str:
        path = config_dir(self.rt.env) / "searxng-secret"
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            old = os.umask(0o077)
            try:
                path.write_text(secrets.token_hex(24))
            finally:
                os.umask(old)
        return path.read_text().strip()

    def names_file(self) -> Path:
        path = config_dir(self.rt.env) / "home-names.txt"
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(NAMES_TEMPLATE)
            path.chmod(0o600)
        return path

    def share_with_household(self, agents: Mapping[str, Mapping[str, Any]]) -> List[str]:
        """Give each ``+`` name a page in the household brain's people/ folder if it has none yet.
        Only adds: a page is never removed or changed here (the person may have written in it)."""
        from gateway import brain_reader
        shared = shared_names(self.names_file().read_text())
        made = []
        for name, a in agents.items():
            if a.get("role") != "household" or not shared:
                continue
            try:
                listing = brain_reader.list_index(self.rt, name)
            except Exception:
                continue
            have = {str(p.get("title", "")).casefold() for p in listing.get("pages") or [] if str(p.get("folder", "")).split("/")[0] == "people"}
            for person in shared:
                if person.casefold() in have:
                    continue
                try:
                    brain_reader.create_page(self.rt, name, "people", person)
                    made.append(person)
                except Exception:
                    continue
        if made:
            print(f"web reader: {len(made)} shared name(s) given a page in the household brain")
        return made

    def private_names(self, agents: Mapping[str, Mapping[str, Any]]) -> Tuple[List[str], List[str]]:
        from gateway import brain_reader
        names, exact = parse_names(self.names_file().read_text())
        names += own_names(agents)
        for name in household_brains(agents):     # who each brain knows: its people/ pages
            try:
                listing = brain_reader.list_index(self.rt, name)
            except Exception:
                continue
            names += [p["title"] for p in listing.get("pages") or [] if str(p.get("folder", "")).split("/")[0] == "people"]
        more, more_exact = household_names(self.rt)
        return names + more, exact + more_exact

    def running(self) -> bool:
        return self._running(READER)

    def up(self) -> bool:
        """Start or update both containers. True when either was (re)started."""
        agents = {n: self.rt.load(n) for n in self.rt.defined()}
        web_agents = {n: a for n, a in agents.items() if uses_web(a)}
        changes_agents = {n: a for n, a in agents.items() if uses_changes(a)}
        if not web_agents and not changes_agents:
            return False
        if NETWORK not in self.rt.run(["docker", "network", "ls", "--format", "{{.Name}}"], check=False).split():
            self.rt.run(["docker", "network", "create", NETWORK])
        changed = self._up_searxng() if web_agents else False
        tokens = {n: self.token_for(n) for n in web_agents}
        changes_tokens = {n: self.token_for(n, CHANGES_TOKEN_ENV) for n in changes_agents}
        self.share_with_household(agents)
        names, exact = self.private_names(agents)
        docmost = self.docmost()
        config = json.dumps(reader_config(agents, tokens, names, exact, self.place(), changes_tokens, docmost,
                                          self.country(), page_reader(agents, self.bind_address()),
                                          table_web_off(getattr(self.rt, "env", None)),
                                          table_tables_off(getattr(self.rt, "env", None)),
                                          table_shopping_off(getattr(self.rt, "env", None)),
                                          self.shop_token() if web_agents else ""),
                            indent=1, sort_keys=True, ensure_ascii=False)
        login = "".join(f"{k}={docmost[k]}\n" for k in ("DOCMOST_EMAIL", "DOCMOST_PASSWORD") if docmost.get(k))
        github = self.github_token() if changes_agents else ""
        shopify = self.shopify_key() if web_agents else ""
        git_dir = Path(self.rt.repo) / ".git"
        book = BOOK_FILE.read_text() if BOOK_FILE.exists() else ""
        stamp = hashlib.sha256((config + SERVICE_FILE.read_text() + SHOP_FILE.read_text() + book + READER_IMAGE + github + login + shopify).encode()).hexdigest()[:16]
        if self._running(READER) and self._label(READER) == stamp:
            return changed
        self._write_volume(READER_VOLUME, "config.json", config, "1000:1000")
        self._write_volume(READER_VOLUME, "github-token", github, "1000:1000")
        self._write_volume(READER_VOLUME, "docmost", login, "1000:1000")
        self._write_volume(READER_VOLUME, "shopify", shopify, "1000:1000")
        if changes_agents and not github:
            print(f"web reader: no {GITHUB_TOKEN_FILE} in {config_dir(self.rt.env)}; the daily changes are off")
        mount_git = ["-v", f"{git_dir}:/repo-git:ro"] if git_dir.is_dir() else []
        if self.rt.runner.run(["docker", "volume", "inspect", NAMES_VOLUME]).returncode != 0:
            self.rt.run(["docker", "volume", "create", NAMES_VOLUME])
            self.rt.run(["docker", "run", "--rm", "--network", "none", "-v", f"{NAMES_VOLUME}:/v", "alpine:3",
                         "sh", "-c", "touch /v/added.txt && chown -R 1000:1000 /v && chmod 0600 /v/added.txt"])
        self.rt.run(["docker", "rm", "-f", READER], check=False)
        self.rt.run(["docker", "run", "-d", "--name", READER, "--restart", "unless-stopped",
                     "--label", f"logos.web.stamp={stamp}", "--network", NETWORK, "--user", "1000:1000",
                     "--memory", "192m", "--read-only", "--cap-drop", "ALL",       # 192m: pictures for requests wait in memory
                     "-p", f"{self.bind_address()}:{PORT}:{PORT}",
                     "-p", f"{self.bind_address()}:{WEATHER_PORT}:{WEATHER_PORT}",
                     "-v", f"{READER_VOLUME}:/data:ro", "-v", f"{NAMES_VOLUME}:/names",
                     "-v", f"{SERVICE_FILE}:/app/web_service.py:ro", "-v", f"{SHOP_FILE}:/app/shopify_agent.py:ro",
                     *(["-v", f"{BOOK_FILE}:/app/changelog_book.py:ro"] if book else []),
                     "-e", "WEB_CHANGELOG_STATE=/names/changelog.json",
                     "-e", "WEB_CONFIG=/data/config.json", "-e", f"WEB_PORT={PORT}",
                     "-e", f"WEB_WEATHER_PORT={WEATHER_PORT}",
                     "-e", "WEB_ADDED_NAMES=/names/added.txt", "-e", "WEB_GITHUB_TOKEN=/data/github-token", "-e", "WEB_DOCMOST=/data/docmost",
                     "-e", "WEB_SHOPIFY=/data/shopify",
                     *mount_git,
                     "--entrypoint", "python3", READER_IMAGE, "/app/web_service.py"])
        self._wait()
        return True

    def _up_searxng(self) -> bool:
        settings = SETTINGS.format(secret=self._secret())
        stamp = hashlib.sha256((settings + SEARXNG_IMAGE).encode()).hexdigest()[:16]
        if self._running(SEARXNG) and self._label(SEARXNG) == stamp:
            return False
        self._write_volume(SEARXNG_VOLUME, "settings.yml", settings, SEARXNG_UID)
        self.rt.run(["docker", "rm", "-f", SEARXNG], check=False)
        self.rt.run(["docker", "run", "-d", "--name", SEARXNG, "--restart", "unless-stopped",
                     "--label", f"logos.web.stamp={stamp}", "--network", NETWORK, "--user", SEARXNG_UID,
                     "--memory", "512m", "--read-only", "--tmpfs", "/var/cache/searxng:uid=977,gid=977",
                     "--tmpfs", "/tmp", "--cap-drop", "ALL",
                     "-v", f"{SEARXNG_VOLUME}:/etc/searxng:ro", SEARXNG_IMAGE])
        return True

    def _wait(self, tries: int = 30) -> None:
        for _ in range(tries):
            try:
                self.rt.runner.http(f"http://{self.bind_address()}:{PORT}/health", timeout=3)
                return
            except Exception:
                self.rt.runner.sleep(1)
        raise TimeoutError("the web reader did not start; see: docker logs " + READER)

    def down(self) -> None:
        for c in (READER, SEARXNG):
            self.rt.run(["docker", "rm", "-f", c], check=False)

    def status(self) -> str:
        parts = [f"{c}: {'running' if self._running(c) else 'not running'}" for c in (SEARXNG, READER)]
        return "web reader: " + ", ".join(parts) + f" (agents reach it at {self.url()})"
