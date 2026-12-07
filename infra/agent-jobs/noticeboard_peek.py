"""Pre-run script for the noticeboard check (7 Dec): fetches what is new for this agent before its model runs, so
the model's one job is to act on it. Standard library only.

On 7 Dec a check's model never called read_messages: it read brain pages instead, then the same missing page 34
times, and its muddled last words reached its person's chat. The check's prompt now carries the messages itself.

- What it prints is what read_messages would return (the new messages, the requests still waiting for this agent's
  answer, its own requests that lapsed), from the noticeboard's ``/peek``, which marks nothing read.
- Nothing new: it prints nothing, and hermes skips the model run.
- The messages stay unread until the check has answered: the logos-job-limits plugin then marks exactly these read
  (``/seen``). A check that fails or is stopped leaves them unread, and the next check shows them again.
- The noticeboard unreachable: one line telling the model to call read_messages once, as before.
"""
import json

MARK = "[Logos fetched the noticeboard for this check:]"     # logos-job-limits FETCHED_MARK
NOT_FETCHED = "[Logos could not fetch the noticeboard for this check: call read_messages once.]"
KEYS = ("messages", "waiting_for_your_answer", "expired_requests")


def text(got) -> str:
    """The script's output for what /peek returned ('' when nothing is new)."""
    if not isinstance(got, dict):
        return NOT_FETCHED
    shown = {k: list(got.get(k) or []) for k in KEYS}
    if not shown["messages"] and not shown["expired_requests"]:
        return ""
    return MARK + "\n" + json.dumps(shown, ensure_ascii=False) + "\nThis is what read_messages would show you now."


def main() -> None:
    import urllib.request
    try:
        env = dict(l.strip().split("=", 1) for l in open("/opt/data/.env") if "=" in l and not l.startswith("#"))
        req = urllib.request.Request(env["LOGOS_NOTICEBOARD_POLL_URL"] + "/peek",
                                     headers={"Authorization": "Bearer " + env["LOGOS_NOTICEBOARD_TOKEN"]})
        out = text(json.load(urllib.request.urlopen(req, timeout=10)))
    except Exception:
        out = NOT_FETCHED
    if out:
        print(out)


if __name__ == "__main__":
    main()
