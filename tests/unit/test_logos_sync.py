"""scripts/logos-sync: which brains the shared Syncthing container serves."""
import importlib.machinery, importlib.util, pathlib

_path = str(pathlib.Path(__file__).resolve().parents[2] / "scripts" / "logos-sync")
_loader = importlib.machinery.SourceFileLoader("logos_sync", _path)
sync = importlib.util.module_from_spec(importlib.util.spec_from_loader("logos_sync", _loader))
_loader.exec_module(sync)


def test_agents_come_from_brain_mounts_only():
    mounts = [
        {"Destination": "/var/syncthing/config", "Name": "logos-sync"},
        {"Destination": "/var/syncthing/brains/greg", "Name": "logos-brain-greg"},
        {"Destination": "/var/syncthing/brains/bere", "Name": "logos-brain-bere"},
        {"Destination": "/var/syncthing", "Name": "anonymous"},
    ]
    assert sync.agents_from_mounts(mounts) == ["bere", "greg"]


def test_no_mounts_means_no_agents():
    assert sync.agents_from_mounts([]) == []


def test_syncthing_is_set_up_with_nothing_through_other_servers():
    """Privacy audit, 4 Dec: no global discovery, relays or NAT traversal; local discovery stays."""
    o = sync.OPTIONS
    assert o["globalAnnounceEnabled"] is False and o["relaysEnabled"] is False and o["natEnabled"] is False
    assert o["localAnnounceEnabled"] is True and o["urAccepted"] == -1 and o["crashReportingEnabled"] is False
    defaults = {"globalAnnounceEnabled": True, "relaysEnabled": True, "natEnabled": True, "localAnnounceEnabled": True,
                "urAccepted": -1, "crashReportingEnabled": False}
    assert sync.needs_change(defaults) == {"globalAnnounceEnabled": False, "relaysEnabled": False, "natEnabled": False}
    assert sync.needs_change({**defaults, **sync.OPTIONS}) == {}
    assert sync.privacy_line(defaults).startswith("NOT private: global discovery, relays, NAT traversal")
    assert sync.privacy_line(sync.OPTIONS).startswith("private")


def test_private_applies_only_what_is_missing(monkeypatch):
    patches = []
    state = {"globalAnnounceEnabled": True, "relaysEnabled": True, "natEnabled": True, "localAnnounceEnabled": True}

    def api(path, method="GET", body=None):
        if path == "/rest/config/options":
            if method == "PATCH":
                patches.append(body)
                state.update(body)
            return dict(state)
        if path == "/rest/config/restart-required":
            return {"requiresRestart": False}
        return None
    monkeypatch.setattr(sync, "api", api)
    assert sync.private() is True
    assert state["globalAnnounceEnabled"] is False and state["relaysEnabled"] is False and state["natEnabled"] is False
    assert state["localAnnounceEnabled"] is True
    assert sync.private() is False                      # already private: nothing sent
    assert len(patches) == 1
