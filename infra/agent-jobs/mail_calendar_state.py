"""Monitor script for the mail-to-calendar check (C6): prints a fingerprint that changes only when a new email is
waiting to be looked at for dates. Unchanged output means no model call. Standard library only.

As with the noticeboard check (story D1), a failed model run must not lose mail: while emails wait, the fingerprint
carries a stamp for the current half hour, so the check runs again every 30 minutes until they are marked done."""
import json
import pathlib
import time

CACHE = pathlib.Path("/opt/data/.mail_calendar_state")


def half_hour(now: float) -> str:
    t = time.localtime(now)
    return time.strftime("%Y-%m-%dT%H:", t) + ("00" if t.tm_min < 30 else "30")


def fingerprint(peek: dict, now: float, last: str) -> str:
    if not peek.get("waiting"):
        return last or "nothing waiting"                 # the same as before: handling mail is not itself a change
    return f"waiting up to {peek.get('newest', '')}, retry {half_hour(now)}"


def main() -> None:
    import urllib.request
    env = dict(l.strip().split("=", 1) for l in open("/opt/data/.env") if "=" in l and not l.startswith("#"))
    last = CACHE.read_text().strip() if CACHE.exists() else ""
    try:
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                           "params": {"name": "mail_for_calendar", "arguments": {"peek": True}}}).encode()
        req = urllib.request.Request(env["LOGOS_MAIL_URL"], data=body, headers={
            "Authorization": "Bearer " + env["LOGOS_MAIL_TOKEN"], "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream"})
        reply = json.load(urllib.request.urlopen(req, timeout=15))
        peek = json.loads(reply["result"]["content"][0]["text"]) if not reply["result"].get("isError") else {}
        state = fingerprint(peek, time.time(), last)
        CACHE.write_text(state)
    except Exception:
        state = last or "nothing waiting"                # mail service unreachable: trigger nothing
    print(state)


if __name__ == "__main__":
    main()
