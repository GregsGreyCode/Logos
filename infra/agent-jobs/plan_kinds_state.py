"""Monitor script for filling in what kind of plan (Greg, 2 Dec): prints a fingerprint of the coming events that
say nothing about it. Unchanged output means no model call, so the model runs only when a new one appears (an
event left alone because it could not be told stays as it is, and does not run the model again). Standard library
only."""
import json
import pathlib

CACHE = pathlib.Path("/opt/data/.plan_kinds_state")


def fingerprint(peek: dict, last: str) -> str:
    if not peek.get("waiting"):
        return "nothing waiting"
    return f"{peek['waiting']} waiting {peek.get('fingerprint', '')}"


def main() -> None:
    import urllib.request
    last = CACHE.read_text().strip() if CACHE.exists() else ""
    try:
        env = dict(l.strip().split("=", 1) for l in open("/opt/data/.env") if "=" in l and not l.startswith("#"))
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                           "params": {"name": "untagged_events", "arguments": {"peek": True}}}).encode()
        req = urllib.request.Request(env["LOGOS_CALENDAR_URL"], data=body, headers={
            "Authorization": "Bearer " + env["LOGOS_CALENDAR_TOKEN"], "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream"})
        reply = json.load(urllib.request.urlopen(req, timeout=15))
        peek = json.loads(reply["result"]["content"][0]["text"]) if not reply["result"].get("isError") else {}
        state = fingerprint(peek, last)
        CACHE.write_text(state)
    except Exception:
        state = last or "nothing waiting"                # calendar unreachable: trigger nothing
    print(state)


if __name__ == "__main__":
    main()
