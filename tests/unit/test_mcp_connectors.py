"""MCP servers as home connectors: gateway/mcp_connectors.py, through the gate's questions (homelab_gate)."""
import json
import os

import pytest

from gateway import homelab_gate as hg
from gateway import mcp_connectors as mcp
from tests.unit.test_home_connectors import ADMINS, GARY, serve

KEY = "made-up-key"
TOOLS = [{"name": "list_notes", "description": "List the notes.", "inputSchema": {"type": "object"},
          "annotations": {"readOnlyHint": True}},
         {"name": "delete_note", "description": "Delete one note.",
          "inputSchema": {"type": "object", "properties": {"id": {"type": "string"}}}},
         {"name": "says_nothing", "inputSchema": {"type": "object"}, "annotations": {"readOnlyHint": False}},
         {"name": "bad name!"}, "not a tool"]


@pytest.fixture
def env(tmp_path):
    return {"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "config")}


@pytest.fixture(autouse=True)
def fresh():
    mcp._TOOLS.clear(); mcp._FAILED.clear()
    yield
    mcp._TOOLS.clear(); mcp._FAILED.clear()


@pytest.fixture
def server():
    calls = []

    def handler(method, path, query, body, headers, full):
        if headers.get("Authorization") != f"Bearer {KEY}":
            return 401, {}, {}
        calls.append(body)
        m = body.get("method")
        if "id" not in body:
            return 202, {}, {}
        if m == "initialize":
            return 200, {"jsonrpc": "2.0", "id": body["id"], "result": {"protocolVersion": mcp.PROTOCOL}}, {"Mcp-Session-Id": "s1"}
        if m == "tools/list":
            return 200, {"jsonrpc": "2.0", "id": body["id"], "result": {"tools": TOOLS}}, {}
        if m == "tools/call":
            name = body["params"]["name"]
            return 200, {"jsonrpc": "2.0", "id": body["id"], "result": {
                "content": [{"type": "text", "text": f"{name} ran with {json.dumps(body['params']['arguments'])}"}]}}, {}
        return 200, {"jsonrpc": "2.0", "id": body["id"], "error": {"message": "no such method"}}, {}
    srv, base = serve(handler)
    yield base + "/mcp", calls
    srv.shutdown()


def add(env, url, access=None, agents=("alex-agent", "household")):
    sid = mcp.save_server(env, None, {"name": "Notes", "url": url, "key": KEY})
    if access:
        mcp.save_server(env, sid, {"access": access}, agents)
    return sid


def called(calls):
    return [c["params"]["name"] for c in calls if c.get("method") == "tools/call"]


def test_only_home_addresses_are_taken(env, monkeypatch):
    for bad in ("ftp://files.example", "http://user:pw@notes.example", "notes.example", ""):
        with pytest.raises(mcp.Bad):
            mcp.save_server(env, None, {"name": "Notes", "url": bad})
    monkeypatch.setattr(mcp.socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("93.184.216.34", 80))])
    with pytest.raises(mcp.Bad, match="home network"):
        mcp.save_server(env, None, {"name": "Notes", "url": "http://notes.example/mcp"})
    monkeypatch.setattr(mcp.socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("192.168.0.9", 80)), (2, 1, 6, "", ("93.184.216.34", 80))])
    assert not mcp.resolve_home("notes.example", 80)                       # one address outside is enough to refuse
    for ip, home in (("10.1.2.3", True), ("192.168.0.9", True), ("127.0.0.1", True), ("100.100.1.1", True),
                     ("fd00::1", True), ("8.8.8.8", False), ("::ffff:8.8.8.8", False), ("not-an-ip", False)):
        assert mcp._home_ip(ip) is home, ip
    assert mcp.load(env) == {}


def test_a_server_is_saved_without_its_key_ever_shown(env, server):
    url, _ = server
    sid = add(env, url)
    assert sid == "notes" and oct(mcp.path(env).stat().st_mode & 0o777) == "0o600"
    row = mcp.view(env, {"alex-agent": "Alex's agent"})[0]
    assert row["has_key"] and KEY not in json.dumps(row)
    assert row["access"] == [{"agent": "alex-agent", "display_name": "Alex's agent", "level": "none"}]   # no access to begin with
    mcp.save_server(env, sid, {"name": "House notes", "key": ""})          # an empty key keeps the one saved
    assert mcp.load(env)[sid]["key"] == KEY and mcp.load(env)[sid]["name"] == "House notes"
    with pytest.raises(mcp.Bad):
        mcp.save_server(env, sid, {"access": {"someone-else": "all"}}, ("alex-agent",))
    with pytest.raises(mcp.Bad):
        mcp.save_server(env, None, {"name": "house NOTES", "url": url})
    assert mcp.test_server(env, sid)["words"] == "Connected. 3 tools, 1 read only."
    assert mcp.remove_server(env, sid) and mcp.load(env) == {} and not mcp.remove_server(env, sid)


def test_a_wrong_key_and_a_dead_address_say_so(env, server):
    url, _ = server
    sid = mcp.save_server(env, None, {"name": "Notes", "url": url, "key": "wrong"})
    assert mcp.test_server(env, sid) == {"ok": False, "words": "It refused the key."}
    other = mcp.save_server(env, None, {"name": "Gone", "url": "http://127.0.0.1:9/mcp"})
    assert mcp.test_server(env, other) == {"ok": False, "words": "It did not answer at that address."}


def test_no_access_names_nothing(env, server):
    url, calls = server
    add(env, url)
    out, req, _ = mcp.handle(env, "alex-agent", "services", {}, ADMINS, True)
    assert out["services"] == [] and req is None
    out, req, _ = mcp.handle(env, "alex-agent", "call", {"service": "Notes", "tool": "list_notes"}, ADMINS, True)
    assert not out["done"] and req is None and calls == []


def test_read_only_access_runs_only_what_the_server_marks_read_only(env, server):
    url, calls = server
    add(env, url, {"alex-agent": "read"})
    out, _, _ = mcp.handle(env, "alex-agent", "services", {}, ADMINS, True)
    assert [t["tool"] for t in out["services"][0]["tools"]] == ["list_notes"]
    out, req, _ = mcp.handle(env, "alex-agent", "call", {"service": "notes", "tool": "list_notes", "arguments": {"q": "x"}}, ADMINS, True)
    assert out["done"] and "list_notes ran" in out["result"] and out["note"] == mcp.NOTE and req is None
    for tool in ("delete_note", "says_nothing"):                           # unmarked, or marked not read-only: a change
        out, req, line = mcp.handle(env, "alex-agent", "call", {"service": "Notes", "tool": tool}, ADMINS, True)
        assert out["reason"] == "read_only" and req is None and line["event"] == "refused_read_only"
    out, _, _ = mcp.handle(env, "alex-agent", "call", {"service": "Notes", "tool": "bad name!"}, ADMINS, True)
    assert out["reason"] == "unknown"
    assert called(calls) == ["list_notes"]


def test_a_change_waits_for_an_approval_and_runs_as_it_was_asked(env, server):
    url, calls = server
    add(env, url, {"alex-agent": "all"})
    out, req, line = mcp.handle(env, "alex-agent", "call", {"service": "Notes", "tool": "delete_note", "arguments": {"id": "n7"}}, ADMINS, True)
    assert out["asked"] and not out["done"] and called(calls) == []
    assert req["kind"] == "mcp" and req["label"] == "Notes: delete_note" and req["about"] == 'With: {"id": "n7"}' and req["approvers"] == ADMINS
    again, req2, _ = mcp.handle(env, "alex-agent", "call", {"service": "Notes", "tool": "delete_note", "arguments": {"id": "n7"}}, ADMINS, True)
    assert again["reason"] == "waiting" and req2 is None                   # the same call is asked once
    assert hg.decide(env, req["id"], "approve", {"username": "sam", "role": "user"})[0] == 403 and called(calls) == []
    status, body, line = hg.decide(env, req["id"], "approve", GARY)
    assert status == 200 and body["ok"] and called(calls) == ["delete_note"]
    assert [c["params"]["arguments"] for c in calls if c.get("method") == "tools/call"] == [{"id": "n7"}]
    assert line["event"] == "done" and line["kind"] == "mcp"
    out, _, _ = mcp.handle(env, "alex-agent", "services", {}, ADMINS, True)
    assert {"what": "Notes: delete_note", "outcome": "done"} in out["asked_lately"]


def test_a_denial_and_a_lowered_agent_make_no_call(env, server):
    url, calls = server
    sid = add(env, url, {"alex-agent": "all"})
    _, req, _ = mcp.handle(env, "alex-agent", "call", {"service": "Notes", "tool": "delete_note", "arguments": {"id": "a"}}, ADMINS, True)
    assert hg.decide(env, req["id"], "deny", GARY)[1]["decision"] == "deny"
    _, req, _ = mcp.handle(env, "alex-agent", "call", {"service": "Notes", "tool": "delete_note", "arguments": {"id": "b"}}, ADMINS, True)
    mcp.save_server(env, sid, {"access": {"alex-agent": "read"}}, ("alex-agent",))
    status, body, line = hg.decide(env, req["id"], "approve", GARY)
    assert status == 200 and not body["ok"] and line["event"] == "failed" and called(calls) == []
    # Permissions lowered to looking (can_change False): even "all" asks for nothing
    mcp.save_server(env, sid, {"access": {"alex-agent": "all"}}, ("alex-agent",))
    out, req, _ = mcp.handle(env, "alex-agent", "call", {"service": "Notes", "tool": "delete_note"}, ADMINS, False)
    assert out["reason"] == "read_only" and req is None and called(calls) == []


def test_each_household_has_its_own_servers(env, server):
    url, _ = server
    other = hg.household_env(env, "rivers")
    add(other, url, {"river-agent": "read"}, ("river-agent",))
    assert mcp.load(env) == {} and "mcp" in hg.connectors_set_up(other) and "mcp" not in hg.connectors_set_up(env)
    assert mcp.path(other) == hg.config_dir(env) / "households" / "rivers" / "mcp.json"
    assert oct(mcp.path(other).parent.stat().st_mode & 0o777) == "0o700"


def test_an_event_stream_answer_is_read(env):
    raw = b'event: message\ndata: {"jsonrpc":"2.0","method":"notifications/progress"}\n\nevent: message\ndata: {"jsonrpc":"2.0","id":3,"result":{"ok":true}}\n\n'
    assert mcp._reply(raw, "text/event-stream", 3)["result"] == {"ok": True}
    with pytest.raises(mcp.Failed):
        mcp._reply(b"<html>", "text/html", 1)


def test_long_arguments_are_refused(env, server):
    url, calls = server
    add(env, url, {"alex-agent": "all"})
    out, req, _ = mcp.handle(env, "alex-agent", "call", {"service": "Notes", "tool": "delete_note", "arguments": {"id": "x" * 5000}}, ADMINS, True)
    assert out["reason"] == "bad_arguments" and req is None and called(calls) == []


def test_the_approver_sees_every_character_or_nothing_is_asked(env, server):
    url, calls = server
    add(env, url, {"alex-agent": "all"})
    hidden = {"a_note": "x" * 700, "path": "/everything", "recursive": True}
    out, req, _ = mcp.handle(env, "alex-agent", "call", {"service": "Notes", "tool": "delete_note", "arguments": hidden}, ADMINS, True)
    assert out["reason"] == "bad_arguments" and req is None and called(calls) == []
    args = {"path": "/notes/old", "recursive": True}
    _, req, _ = mcp.handle(env, "alex-agent", "call", {"service": "Notes", "tool": "delete_note", "arguments": args}, ADMINS, True)
    assert req["about"] == "With: " + json.dumps(args, sort_keys=True)


def test_a_lowered_permissions_cell_stops_an_approval(env, server, monkeypatch):
    url, calls = server
    add(env, url, {"alex-agent": "all"})
    _, req, _ = mcp.handle(env, "alex-agent", "call", {"service": "Notes", "tool": "delete_note"}, ADMINS, True)
    from gateway import permission_table
    monkeypatch.setattr(permission_table, "level_of", lambda e, a, c: "read")
    status, body, line = hg.decide(env, req["id"], "approve", GARY)
    assert not body["ok"] and line["event"] == "failed" and called(calls) == []


def test_no_proxy_is_used_and_odd_answers_do_not_break(env, server, monkeypatch):
    assert not any(isinstance(h, mcp.urllib.request.ProxyHandler) and h.proxies for h in mcp._OPENER.handlers)
    for bad in ("http://notes.example:99999/", "http://[bad/", "http://notes.example/a b"):
        with pytest.raises(mcp.Bad):
            mcp.save_server(env, None, {"name": "Notes", "url": bad})
    with pytest.raises(mcp.Failed):
        mcp._reply(("[" * 100000).encode(), "application/json", 1)
    url, calls = server
    sid = add(env, url)
    monkeypatch.setattr(mcp.Session, "call", lambda self, m, p=None: {"tools": 5})
    assert mcp.test_server(env, sid)["words"] == "Connected. 0 tools, 0 read only."


def test_a_new_address_forgets_the_key_and_a_dead_server_is_not_asked_in_a_loop(env, server, monkeypatch):
    url, calls = server
    sid = add(env, url, {"alex-agent": "read"})
    mcp.save_server(env, sid, {"url": url + "/"})
    assert mcp.load(env)[sid]["key"] == ""
    n = []
    monkeypatch.setattr(mcp, "fetch_tools", lambda u, k: n.append(1) or (_ for _ in ()).throw(mcp.Failed("It did not answer at that address.")))
    for _ in range(3):
        out, _, _ = mcp.handle(env, "alex-agent", "services", {}, ADMINS, True)
        assert out["services"][0]["problem"] == "It did not answer at that address."
    assert len(n) == 1


def test_home_ranges_are_exact():
    for ip in ("0.0.0.0", "240.0.0.1", "192.0.2.1", "2002:0808:0808::1", "2001:0::1"):
        assert not mcp._home_ip(ip), ip
