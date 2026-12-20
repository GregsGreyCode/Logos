#!/usr/bin/env python3
"""Write a note into the brain for each file in the vault (F47, phase 1). No model reads it live: this runs on a
timer, behind the people's own chats (its model requests say they are scheduled work).

The logos-vault plugin keeps every photo and document sent to the agent in /opt/data/vault (with a small
``meta/<id>.json``). This reads each one that has no note yet and writes ``brain/files/<date>-<name>-<id>.md``:

- a photo or a screenshot: the local vision model transcribes its text exactly (tables kept as tables) and says
  what it shows;
- a PDF with a text layer, a Word document, a text file: its text, with a short summary above it when it is long;
- anything else, or a scan with no text layer: just who sent it, when and what it is (a scan is read in a later
  phase, when it can be rendered to an image).

Then the retention (phase 3): files are kept 90 days after they were last sent unless pinned on the Vault screen,
then 30 days in the graveyard, then removed for good; and a small thumbnail of each photo for the Vault screen.

Three files per run at most, only one that needs the model (a big image takes minutes at the model's speed). A file that fails three times gets a
note saying so. If the model server is off, nothing is counted and the next run tries again. The original is
never touched. Prints nothing unless something is wrong. Standard library; python-docx and pypdf are used when
the agent's Python has them.
"""
import base64
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HOME = Path(os.environ.get("HERMES_HOME", "/opt/data"))
VAULT = HOME / "vault"
META = VAULT / "meta"
NOTES = HOME / "brain" / "files"
MAX_PER_RUN = 3             # files per run, but only ONE that needs the model (a table photo takes minutes)
RUN_SECONDS = 600           # a run never holds the agent's job tick longer than this
HEALTH_SECONDS = 5
MAX_TRIES = 3
TEXT_CAP = 24000            # characters of a document's text kept in its note
SUMMARY_MIN = 1500          # a document longer than this also gets a short summary
IMAGE_SIDE = 2000           # a photo is sent at most this many pixels on its longest side
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".heif"}
HEIF_EXT = {".heic", ".heif"}  # iPhone photos: read through pillow-heif (in the agent image), sent on as JPEG
TEXT_EXT = {".txt", ".md", ".csv", ".tsv", ".json", ".log", ".yaml", ".yml", ".ics", ".html", ".htm", ".xml"}
# The model guard queues a request behind people's chats when its text says so.
SCHEDULED = "You are running as a scheduled cron job."


class ModelOff(Exception):
    """The model server did not answer: try again next time, count nothing."""


def env_file():
    try:
        return dict(l.strip().split("=", 1) for l in open(HOME / ".env") if "=" in l and not l.startswith("#"))
    except OSError:
        return {}


def model_conf():
    """(base_url, model, key) from the agent's config.yaml and .env; LOGOS_MODEL_* in the environment win."""
    url, name, key = os.environ.get("LOGOS_MODEL_URL", ""), os.environ.get("LOGOS_MODEL_NAME", ""), os.environ.get("LOGOS_MODEL_KEY", "")
    if not (url and name):
        try:
            text = (HOME / "config.yaml").read_text()
            block = re.search(r"^model:\n((?:[ \t]+.*\n)+)", text, re.M)
            lines = block.group(1) if block else ""
            url = url or (re.search(r"base_url:\s*(\S+)", lines) or [None, ""])[1]
            name = name or (re.search(r"default:\s*(\S+)", lines) or [None, ""])[1]
        except OSError:
            pass
    return url.rstrip("/"), name, key or env_file().get("LOGOS_MODEL_KEY", "")


STATE = {"alive": None, "used": False, "deadline": 0.0}


def model_alive(conf):
    """One cheap question to the model server before any real request: a switched-off GPU costs one quick call."""
    if STATE["alive"] is None:
        url, _, key = conf
        req = urllib.request.Request(url + "/models", headers={"Authorization": "Bearer " + key})
        try:
            urllib.request.urlopen(req, timeout=HEALTH_SECONDS).read(1)
            STATE["alive"] = True
        except urllib.error.HTTPError as e:
            STATE["alive"] = e.code not in (502, 503, 504)          # a 404 means "no such page", the server is there
        except (urllib.error.URLError, ConnectionError, TimeoutError, OSError):
            STATE["alive"] = False
    if not STATE["alive"]:
        raise ModelOff("the model server is not answering")


def chat(conf, content, max_tokens, timeout=900):
    """The model's words. An answer with none (it can spend its whole length thinking first) is asked for once more,
    without thinking and with twice the room (20 Dec: a photo's note was given up after three empty answers)."""
    text = _ask(conf, content, max_tokens, timeout)
    if not text:
        text = _ask(conf, content, 2 * max_tokens, timeout, {"reasoning_effort": "none"})
    if not text:
        raise ValueError("the model gave no words")
    return text


def _ask(conf, content, max_tokens, timeout, extra=None):
    url, name, key = conf
    if not (url and name):
        raise ModelOff("no model configured")
    model_alive(conf)
    left = STATE["deadline"] - time.time() if STATE["deadline"] else timeout
    if left < 120:
        raise ModelOff("out of time for this run")
    timeout = min(timeout, left)
    STATE["used"] = True
    body = {"model": name, "max_tokens": max_tokens, "temperature": 0.2, "messages": [
        {"role": "system", "content": SCHEDULED + " You make accurate notes for a household assistant's memory."},
        {"role": "user", "content": content}], **(extra or {})}
    req = urllib.request.Request(url + "/chat/completions", data=json.dumps(body).encode(), headers={
        "Content-Type": "application/json", "Authorization": "Bearer " + key})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            out = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code in (502, 503, 504):
            raise ModelOff(f"model server answered {e.code}")
        raise
    except (urllib.error.URLError, ConnectionError, TimeoutError, OSError) as e:
        raise ModelOff(str(e)[:120])
    text = ((out.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    return text.strip()


# ── reading each kind of file ────────────────────────────────────────────────────────────────
# The Python the sandbox lets reach the model has no PDF, Word or image libraries; the agent's other Python
# (hermes's own) has them but may not touch the network. Reading a file needs no network, so that one does it,
# as a small subprocess, and only this process talks to the model.
VENV_PYTHON = os.environ.get("LOGOS_VAULT_HELPER_PYTHON", "/opt/hermes/.venv/bin/python")
HELPER = r'''
import base64, io, json, sys
kind, path, side = sys.argv[1], sys.argv[2], int(sys.argv[3])
quality = 70 if side <= 400 else 88               # a thumbnail for the Vault screen, or a photo for the model
if kind == "pdf":
    from pypdf import PdfReader
    pages = []
    for p in PdfReader(path).pages[:60]:
        try:
            pages.append((p.extract_text() or "").strip())
        except Exception:
            pages.append("")
    print(json.dumps({"text": "\n\n".join(t for t in pages if t)}))
elif kind == "docx":
    import docx
    d = docx.Document(path)
    parts = [p.text for p in d.paragraphs if p.text.strip()]
    for t in d.tables:
        for row in t.rows:
            parts.append(" | ".join(c.text.strip() for c in row.cells))
    print(json.dumps({"text": "\n".join(parts)}))
elif kind == "image":
    from PIL import Image, ImageOps
    try:
        import pillow_heif                          # iPhone HEIC/HEIF photos
        pillow_heif.register_heif_opener()
    except Exception:
        pass
    im = Image.open(path)
    im.load()
    im = ImageOps.exif_transpose(im) or im          # a phone photo the right way up
    if max(im.size) > side:
        im.thumbnail((side, side))
    if im.mode not in ("RGB", "L"):
        im = im.convert("RGB")
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=quality)
    print(json.dumps({"jpeg": base64.b64encode(buf.getvalue()).decode()}))
'''


def helper(kind, path, side=IMAGE_SIDE):
    """What the reading helper makes of a file; ImportError when it is not there (that kind is then not read)."""
    import subprocess
    if not os.path.exists(VENV_PYTHON):
        raise ImportError("no helper python")
    r = subprocess.run([VENV_PYTHON, "-c", HELPER, kind, str(path), str(side)], capture_output=True, text=True, timeout=180)
    if r.returncode != 0:
        raise ImportError((r.stderr or "helper failed")[-200:])
    return json.loads(r.stdout)


def image_url(path, mime):
    try:
        data, mime = base64.b64decode(helper("image", path)["jpeg"]), "image/jpeg"      # smaller: a table stays legible
    except ImportError:
        if Path(path).suffix.lower() in HEIF_EXT or str(mime or "").lower() in ("image/heic", "image/heif"):
            raise ValueError("an iPhone (HEIC) photo, and no HEIC reader here")
        data = Path(path).read_bytes()
        if len(data) > 12 * 1024 * 1024:
            raise ValueError("an image too big to send without resizing")
    return f"data:{mime or 'image/png'};base64,{base64.b64encode(data).decode()}"


TITLE = re.compile(r"^\s*TITLE:\s*(.+)$", re.M | re.I)


def split_title(text, fallback):
    m = TITLE.search(text)
    title = (m.group(1).strip().strip("*#") if m else "") or fallback
    return title[:120], TITLE.sub("", text, count=1).strip()


def read_image(meta, conf):
    prompt = ("Describe this file for the notes. Start with one line: TITLE: and a short title. Then transcribe every piece of "
              "text in it exactly, keeping tables as markdown tables with all their rows and columns, and list the dates, "
              "names, amounts and codes. If it is a photo of something else, say what it shows and anything useful about it. "
              "Do not invent anything that is not visible.")
    if meta.get("caption"):
        prompt += f"\nThe person sent it with the words: {meta['caption'][:300]}"
    text = chat(conf, [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": image_url(VAULT / meta["path"], meta.get("mime"))}}], 3500)
    title, words = split_title(text, meta["name"])
    return title, "## What it says\n\n" + words


def read_pdf(path):
    return helper("pdf", path)["text"]


def read_docx(path):
    return helper("docx", path)["text"]


def strip_markup(text):
    return re.sub(r"[ \t]+", " ", re.sub(r"<[^>]+>", " ", text))


def extract_text(meta):
    """The file's own text, or None when this kind cannot be read here."""
    path = VAULT / meta["path"]
    ext = path.suffix.lower()
    try:
        if ext == ".pdf":
            return read_pdf(path) or ""
        if ext == ".docx":
            return read_docx(path)
        if ext in TEXT_EXT:
            raw = path.read_bytes()[:400000].decode("utf-8", "replace")
            return strip_markup(raw) if ext in (".html", ".htm", ".xml") else raw
    except ImportError:
        return None
    return None


def read_document(meta, conf):
    text = extract_text(meta)
    if text is None:
        return meta["name"], "This kind of file is kept but not read yet (only its details are in this note)."
    text = text.strip()
    if len(text) < 40:
        return meta["name"], ("A file with no readable text in it: perhaps a scan. It is kept, and a later version "
                              "will read scans too. Ask the agent to look at the original if needed.")
    title, summary = meta["name"], ""
    if len(text) > SUMMARY_MIN:
        try:
            got = chat(conf, "Write TITLE: and a short title on the first line, then 3 to 6 bullet points on what this document "
                             "is and its key facts (dates, names, amounts). Use only what is in it.\n\n" + text[:12000], 700)
            title, summary = split_title(got, meta["name"])
        except ModelOff:
            raise
        except Exception:
            pass                                    # the text still goes in
    body = (f"## Summary\n\n{summary}\n\n" if summary else "") + "## Contents\n\n" + text[:TEXT_CAP]
    if len(text) > TEXT_CAP:
        body += f"\n\n(…{len(text) - TEXT_CAP} more characters in the original.)"
    return title, body


HEIF_BRANDS = {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1"}


def is_heif(meta):
    """An iPhone HEIC/HEIF photo: by its name, its type, or its first bytes (some apps call one .jpg)."""
    path = VAULT / str(meta.get("path") or "-")
    if path.suffix.lower() in HEIF_EXT or str(meta.get("mime", "")).lower() in ("image/heic", "image/heif"):
        return True
    try:
        with open(path, "rb") as f:
            head = f.read(12)
    except OSError:
        return False
    return head[4:8] == b"ftyp" and head[8:12] in HEIF_BRANDS


def read(meta, conf):
    path = VAULT / meta["path"]
    ext = path.suffix.lower()
    if ext in IMAGE_EXT or (ext == "" and meta.get("mime", "").startswith("image/")):
        meta["read_as"] = "image"
        return read_image(meta, conf)
    return read_document(meta, conf)


# ── the note ─────────────────────────────────────────────────────────────────────────────────

def slug(name):
    base = re.sub(r"\.[A-Za-z0-9]{1,5}$", "", name)
    return re.sub(r"[^a-z0-9]+", "-", base.lower()).strip("-")[:40] or "file"


def human(size):
    if size < 1024:
        return f"{size} bytes"
    return f"{size / 1024:.0f} KB" if size < 1024 * 1024 else f"{size / 1048576:.1f} MB"


def render(meta, title, body):
    day = time.strftime("%Y-%m-%d", time.localtime(meta["kept_at"]))
    sent = [s for s in meta.get("seen", [])] or [{"from": meta.get("from", ""), "at": meta["kept_at"]}]
    who = ", ".join(sorted({s.get("from") or "someone" for s in sent}))
    more = f" (sent {len(sent)} times)" if len(sent) > 1 else ""
    cap = f"\nSent with the words: {meta['caption']}\n" if meta.get("caption") else ""
    return (f"# {title}\n\n"
            f"*Sent by {who} on {day}{more}. The original, \"{meta['name']}\" ({human(meta.get('size', 0))}), is kept in "
            f"the vault as `{meta['id']}`.*{cap}\n{body.rstrip()}\n")


def write_note(meta, title, body):
    NOTES.mkdir(parents=True, exist_ok=True)
    day = time.strftime("%Y-%m-%d", time.localtime(meta["kept_at"]))
    path = NOTES / f"{day}-{slug(meta['name'])}-{meta['id'][:8]}.md"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(render(meta, title, body), encoding="utf-8")
    os.replace(tmp, path)
    return path


def save_meta(meta):
    path = META / f"{meta['id']}.json"
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False)
    os.replace(tmp, path)


# What the digest itself changes in a meta. Everything else (pinned, deleted, restored: the Vault screen; a new
# sending: the plugin) may have changed on disk while a photo was being read, so only these are written back.
OWN = ("state", "tries", "last_error", "note", "title", "digested_at", "read_as")


def save_progress(meta, keys=OWN):
    """Write the digest's own fields into the meta as it is on disk now, so a Pin or a Delete made from the Vault
    screen while a file was being read is kept. A file deleted meanwhile stays deleted (it comes back read)."""
    path = META / f"{meta['id']}.json"
    try:
        disk = json.loads(path.read_text())
    except FileNotFoundError:
        return                                       # removed for good meanwhile: nothing to write back
    except (OSError, ValueError):
        disk = {}
    merged = {**meta, **disk} if disk else dict(meta)
    for k in keys:
        if k in meta:
            merged[k] = meta[k]
    if disk.get("state") in GONE:
        merged["state"], merged["state_before"] = disk["state"], meta.get("state")
    save_meta(merged)


def pending():
    out = []
    for p in sorted(META.glob("*.json")) if META.is_dir() else []:
        try:
            meta = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if meta.get("state") in ("new", "retry") and meta.get("tries", 0) < MAX_TRIES:
            out.append(meta)
        elif (meta.get("state") == "done" and is_heif(meta) and meta.get("read_as") != "image"
              and meta.get("tries", 0) < MAX_TRIES):
            out.append(meta)                         # an iPhone photo kept before HEIC could be read: read it now
    return sorted(out, key=lambda m: m.get("kept_at", 0))


def run(conf=None, limit=MAX_PER_RUN):
    """Process up to ``limit`` files; returns the ids done."""
    conf = conf or model_conf()
    STATE.update(alive=None, used=False, deadline=time.time() + RUN_SECONDS)
    done = []
    for meta in pending()[:limit]:
        if STATE["used"]:
            break                                    # one file that used the model is enough for this run
        try:
            title, body = read(meta, conf)
            note = write_note(meta, title, body)
            meta.update(state="done", note=os.path.relpath(note, HOME), title=title, digested_at=int(time.time()))
        except ModelOff as e:
            print(f"vault: {meta['name']}: the model did not answer ({e}); will try again", file=sys.stderr)
            continue                                 # files that need no model are still done
        except Exception as e:
            meta["tries"] = meta.get("tries", 0) + 1
            meta["last_error"] = f"{type(e).__name__}: {str(e)[:160]}"
            if meta["tries"] >= MAX_TRIES:
                note = write_note(meta, meta["name"], "This file could not be read after several tries "
                                  f"({meta['last_error']}). It is kept; ask an agent to look at the original.")
                meta.update(state="failed", note=os.path.relpath(note, HOME))
            print(f"vault: {meta['name']}: {meta['last_error']}", file=sys.stderr)
        save_progress(meta)
        if meta.get("state") == "done":
            done.append(meta["id"])
    return done


# ── phase 3: 90 days, then 30 in the graveyard; pinned files stay; thumbnails ─────────────────
# Files are kept for 90 days after they were last sent, unless someone pinned them on the Vault screen. Then they
# go to the graveyard (vault/graveyard/, left out of the backups) for 30 days, where the Vault screen can bring
# them back, and then they are removed for good: the original, its note, its thumbnail and its meta. A file
# deleted on the Vault screen goes to the same graveyard. While a file is in the graveyard its note is out of the
# brain (in vault/graveyard/notes/), so the agent no longer finds it; restored, the note goes back.
KEEP_DAYS = 90
GRAVE_DAYS = 30
DAY = 86400
GONE = ("deleted", "expired")
GRAVE = VAULT / "graveyard"
THUMBS = VAULT / "thumbs"
THUMB_SIDE = 320
THUMBS_PER_RUN = 20
# A browser other than Safari cannot show a HEIC photo, so the Vault screen opens this JPEG copy of it instead
# (vault/previews/<id>.jpg; the original is still what Download gives).
PREVIEWS = VAULT / "previews"
PREVIEW_SIDE = 2000


def last_sent(meta):
    """When the file was last sent (or brought back from the graveyard): its 90 days count from then."""
    return max([int(meta.get("kept_at") or 0), int(meta.get("restored_at") or 0)] + [int(s.get("at") or 0) for s in meta.get("seen") or []])


def _note_path(meta):
    rel = str(meta.get("note") or "")
    if not rel.startswith("brain/files/") or "/" in rel[len("brain/files/"):] or not rel.endswith(".md"):
        return None
    return HOME / rel


def _original_name(meta):
    name = os.path.basename(str(meta.get("path") or ""))
    return name if name and name.startswith(str(meta.get("id") or "-")) else ""


def _mkdir(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)


def park_note(meta):
    note = _note_path(meta)
    if note and note.is_file():
        _mkdir(GRAVE / "notes")
        os.replace(note, GRAVE / "notes" / note.name)


def unpark_note(meta):
    note = _note_path(meta)
    parked = GRAVE / "notes" / note.name if note else None
    if parked and parked.is_file() and not note.exists():
        _mkdir(note.parent)
        os.replace(parked, note)


def purge(meta):
    """Removed for good: the original in the graveyard, its parked note, its thumbnail, preview and meta."""
    name = _original_name(meta)
    note = _note_path(meta)
    for p in ([GRAVE / name] if name else []) + ([GRAVE / "notes" / note.name] if note else []) + [
            THUMBS / f"{meta['id']}.jpg", PREVIEWS / f"{meta['id']}.jpg", META / f"{meta['id']}.json"]:
        try:
            p.unlink()
        except FileNotFoundError:
            pass


def tidy(now=None):
    """Retention, once a run: expire what is over 90 days old and not pinned, remove for good what has been in
    the graveyard 30 days, and keep each note where its file is (in the brain, or parked)."""
    now = int(now or time.time())
    counts = {"expired": 0, "removed": 0}
    for p in sorted(META.glob("*.json")) if META.is_dir() else []:
        try:
            meta = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if meta.get("id") != p.stem:
            continue
        if meta.get("state") in GONE:
            since = int(meta.get("deleted_at") or meta.get("expired_at") or now)
            if now - since >= GRAVE_DAYS * DAY:
                purge(meta)
                counts["removed"] += 1
            else:
                park_note(meta)
            continue
        if not meta.get("pinned") and now - last_sent(meta) >= KEEP_DAYS * DAY:
            name = _original_name(meta)
            if name and (VAULT / meta["path"]).is_file():
                _mkdir(GRAVE)
                os.replace(VAULT / meta["path"], GRAVE / name)
            meta.update(state_before=meta.get("state"), state="expired", expired_at=now)
            save_meta(meta)
            park_note(meta)
            counts["expired"] += 1
        else:
            unpark_note(meta)
    return counts


def _write_jpeg(folder, fid, data):
    _mkdir(folder)
    out = folder / f"{fid}.jpg"
    fd = os.open(str(out) + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.replace(str(out) + ".tmp", out)


def thumbs(limit=THUMBS_PER_RUN):
    """A small picture of each photo for the Vault screen (vault/thumbs/<id>.jpg), and for an iPhone (HEIC) photo
    a full-size JPEG copy the browser can open (vault/previews/<id>.jpg); no model needed."""
    made = 0
    for p in sorted(META.glob("*.json")) if META.is_dir() else []:
        if made >= limit:
            break
        try:
            meta = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        path = VAULT / str(meta.get("path") or "-")
        if (meta.get("state") in GONE or meta.get("id") != p.stem or not path.is_file()
                or not (path.suffix.lower() in IMAGE_EXT or str(meta.get("mime", "")).startswith("image/"))):
            continue
        heif = is_heif(meta)
        # "failed" from before HEIC could be read gets one more try for a HEIC photo; "failed-heif" does not.
        if meta.get("thumb") == "failed-heif" or (meta.get("thumb") == "failed" and not heif):
            continue
        want = [(THUMBS, THUMB_SIDE)] + ([(PREVIEWS, PREVIEW_SIDE)] if heif else [])
        want = [(folder, side) for folder, side in want if not (folder / f"{meta['id']}.jpg").exists()]
        if not want:
            continue
        try:
            for folder, side in want:
                _write_jpeg(folder, meta["id"], base64.b64decode(helper("image", path, side)["jpeg"]))
            if heif and not meta.get("preview"):
                meta["preview"] = True               # the Vault screen opens the JPEG copy
                save_progress(meta, ("preview",))
        except ImportError as e:
            if "no helper" in str(e):
                return made                          # no reading helper here: no thumbnails, the screen shows an icon
            meta["thumb"] = "failed-heif" if heif else "failed"     # a picture it cannot open: not tried every run
            save_progress(meta, ("thumb",))
            continue
        made += 1
    return made


# ── phase 2: the search index ────────────────────────────────────────────────────────────────
# After the notes, the vault's search index (logos-vault/vault_index.py) is brought up to date: new notes in,
# deleted files out, and pieces embedded for search by meaning. The first run after it arrives is also the
# backfill of every file kept before. With the embedder off, the words are still indexed.
INDEX_SECONDS = 120
INDEX_MODULE = Path(os.environ.get("LOGOS_VAULT_INDEX", str(HOME / "plugins" / "logos-vault" / "vault_index.py")))


def index(seconds=INDEX_SECONDS):
    if not INDEX_MODULE.exists():
        return None
    import importlib.util
    spec = importlib.util.spec_from_file_location("logos_vault_index", INDEX_MODULE)
    vi = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(vi)
    left = (STATE["deadline"] - time.time()) if STATE["deadline"] else seconds
    stats = vi.sync(str(HOME), vi.default_embedder(str(HOME), timeout=60), deadline=time.time() + max(10, min(seconds, left)))
    if stats.get("embedder") == "off":
        print("vault: the embedder did not answer; search by meaning waits for the next run", file=sys.stderr)
    return stats


if __name__ == "__main__":
    try:
        run()
    except Exception as e:                           # a job that never breaks the agent
        print(f"vault: {type(e).__name__}: {e}", file=sys.stderr)
    for step in (tidy, thumbs):                      # phase 3: retention first, so the index then forgets
        try:
            step()
        except Exception as e:
            print(f"vault {step.__name__}: {type(e).__name__}: {e}", file=sys.stderr)
    try:
        index()
    except Exception as e:
        print(f"vault index: {type(e).__name__}: {e}", file=sys.stderr)
    sys.exit(0)
