"""Voice notes as training data for the voice prints, measured on public recordings (docs/voice-prints.md).

Two questions (5 Dec): can a print made from phone audio (the recording in Settings and the voice notes people
send their agents) recognise that person at the house speaker, and how well does it recognise them in voice
notes? Like ``eval_voiceprints.py`` this is a tool: not part of the image, never run by Logos, LibriSpeech
test-clean only (no household audio), against a throwaway ``logos-stt`` container:

    docker run -d --name stt-eval --read-only --tmpfs /tmp -p 127.0.0.1:8111:8101 \\
      -v $PWD/gateway/stt.py:/app/stt.py:ro -v $PWD/gateway/voiceprint.py:/app/voiceprint.py:ro \\
      -e STT_TOKEN=testtoken -e HOME=/tmp logos-stt:3 python /app/stt.py
    python infra/stt/eval_voice_notes.py collect .../LibriSpeech/test-clean OUT     # notes.json
    python infra/stt/eval_voice_notes.py speaker OUT     # phone-trained prints against speaker-like commands
    python infra/stt/eval_voice_notes.py judged OUT      # the rule Logos uses for the notes at the speaker
    python infra/stt/eval_voice_notes.py notes OUT       # recognising the person in their voice notes

Per speaker: a recording as in Settings (13 s, clean), ten voice notes (5 to 25 s, through Opus at 32 kbit/s
as the Logos page records them, a little room noise), three commands heard at the speaker to learn from and
sixteen to test with (1.2 to 3 s, the "far" and "far2" rooms of eval_voiceprints.py). No utterance is used twice.

It is a simulation: a real phone microphone and the real speaker in a real room differ more than these do
(28 Nov, in the house: a phone recording scored 0.27 to 0.37 at the speaker). Read the order of the methods,
not the percentages.
"""
import glob
import json
import os
import random
import subprocess
import sys
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from gateway import voiceprint as vp  # noqa: E402

URL, TOKEN = os.environ.get("STT_URL", "http://127.0.0.1:8111"), os.environ.get("STT_TOKEN", "testtoken")
ROOMS = {
    "far": ("highpass=f=200,lowpass=f=3800,aecho=0.8:0.6:30|60:0.3|0.2", 0.012),
    "far2": ("highpass=f=250,lowpass=f=3400,aecho=0.8:0.7:40|90|150:0.4|0.3|0.2", 0.02),
    "phone": ("highpass=f=100", 0.003),
}
NOTES, LEARN, TEST = 10, 3, 16


def _http(method, path, data=None):
    req = urllib.request.Request(URL + path, data=data, method=method, headers={"Authorization": f"Bearer {TOKEN}"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.load(r)


def _dur(p):
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", p],
                                capture_output=True, text=True).stdout)


def _clip(files, out, start=0.0, dur=None, room=None, rng=random, opus=False):
    with open(out + ".txt", "w") as f:
        f.writelines(f"file '{p}'\n" for p in files)
    cmd = ["ffmpeg", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", out + ".txt"]
    cmd += ["-ss", str(start)] if start else []
    cmd += ["-t", str(dur)] if dur else []
    if room:
        flt, amp = ROOMS[room]
        cmd += ["-filter_complex", f"[0:a]{flt}[s];anoisesrc=color=pink:amplitude={amp}:sample_rate=16000:"
                f"seed={rng.randrange(1 << 30)}[n];[s][n]amix=inputs=2:duration=first:normalize=0"]
    cmd += ["-ac", "1"] + (["-c:a", "libopus", "-b:a", "32k"] if opus else ["-ar", "16000"])
    subprocess.run(cmd + [out], check=True)
    return out


def _embed(path, note=False):
    with open(path, "rb") as f:
        return _http("POST", "/embed" + ("?note=1" if note else ""), f.read())


def collect(root, out):
    tmp = os.path.join(out, "tmp")
    os.makedirs(tmp, exist_ok=True)
    rng = random.Random(11)
    data = {"cohort": {"phone": _http("GET", "/cohort")["cohort"],
                       "speaker": _http("GET", "/cohort?channel=speaker")["cohort"]}, "speakers": {}}
    for s in sorted(os.listdir(root)):
        u = sorted(glob.glob(f"{root}/{s}/*/*.flac"))
        rng.shuffle(u)
        acc, total = [], 0.0
        while u and total < 13:
            acc.append(u.pop())
            total += _dur(acc[-1])
        e = _embed(_clip(acc, f"{tmp}/enrol.wav", dur=14))
        if not e["pieces"]:
            continue
        row = {"enrol": e["pieces"] + [e["embedding"]], "notes": [], "learn": [], "test": []}
        for _ in range(NOTES):
            want, files, total = rng.uniform(5, 25), [], 0.0
            while u and total < want:
                files.append(u.pop())
                total += _dur(files[-1])
            if not files:
                break
            g = _embed(_clip(files, f"{tmp}/note.webm", room="phone", rng=rng, opus=True), note=True)
            if g["embedding"]:
                row["notes"].append({"e": g["embedding"], "pieces": g["pieces"], "speech": g["quality"]["speech"]})
        cmds = [p for p in u if _dur(p) >= 3.6][:LEARN + TEST]
        for i, p in enumerate(cmds):
            room, d = ("far", "far2")[i % 2], (1.2, 2.0, 3.0)[i % 3] if i >= LEARN else 2.0
            g = _embed(_clip([p], f"{tmp}/cmd.wav", 0.3, d, room, rng))
            if g["embedding"]:
                row["learn" if i < LEARN else "test"].append({"e": g["embedding"], "speech": g["quality"]["speech"], "room": room})
        data["speakers"][s] = row
        print(s, len(row["notes"]), "notes", len(row["test"]), "tests", file=sys.stderr, flush=True)
    json.dump(data, open(os.path.join(out, "notes.json"), "w"))


# ── scoring ────────────────────────────────────────────────────────────────────────────────

def _np():
    import numpy as np
    return np


def _unit(a):
    np = _np()
    a = np.asarray(a, dtype=float)
    return a / (np.linalg.norm(a, axis=-1, keepdims=True) + 1e-9)


def _score(samples, e):
    """voiceprint.Profile._score: the centre and the three closest, averaged."""
    np = _np()
    a, e = _unit(samples), _unit(e)
    c = _unit(a.sum(0))
    return float((c @ e + np.sort(a @ e)[::-1][:3].mean()) / 2)


def _note_samples(row, n=NOTES, pieces=vp.NOTE_PIECES_KEPT):
    out = []
    for note in row["notes"][:n]:
        out.append(note["e"])
        out += vp.spread(note["pieces"], pieces)
    return out


def _rates(own, others):
    """Own commands recognised with no more than 1 in 1000 of the others' let through, and the equal error rate."""
    np = _np()
    own, others = np.sort(np.asarray(own)), np.sort(np.asarray(others))
    thr = others[-max(1, len(others) // 1000)]
    grid = np.linspace(min(own[0], others[0]), max(own[-1], others[-1]), 2000)
    frr = np.searchsorted(own, grid) / len(own)
    far = 1 - np.searchsorted(others, grid) / len(others)
    i = int(np.argmin(np.abs(frr - far)))
    return float((own > thr).mean()), float((frr[i] + far[i]) / 2), float(thr)


def _batch(samples):
    """voiceprint.Profile._score for many voices at once: ``f(E)`` scores each row of ``E`` against ``samples``."""
    np = _np()
    a = _unit(samples)
    c = _unit(a.sum(0))

    def f(E):
        E = _unit(E)
        sims = np.sort(E @ a.T, axis=1)[:, ::-1][:, :3].mean(1)
        return (E @ c + sims) / 2
    return f


def speaker(out, short=False):
    """Phone-trained prints against commands at the speaker: which way of using the samples is best."""
    np = _np()
    d = json.load(open(os.path.join(out, "notes.json")))
    S, cp, cs = d["speakers"], _unit(d["cohort"]["phone"]), _unit(d["cohort"]["speaker"])
    mp, ms = cp.mean(0), cs.mean(0)                       # what the microphone and the room add, on average

    def centred(x, m):
        return _unit(_unit(x) - m)

    def znormed(f, cohort):
        z = f(cohort)
        mu, sd = z.mean(), z.std() + 1e-9
        return lambda E: (f(E) - mu) / sd

    def methods(row, n):
        enrol, notes, learn = row["enrol"], _note_samples(row, n), [c["e"] for c in row["learn"]]
        pooled = enrol + notes
        fe, fp = _batch(enrol), _batch(pooled)
        fn = _batch(notes) if notes else fe
        fc = _batch(centred(pooled, mp))
        return {
            "the recording in Settings only (today)": fe,
            "+ notes, pooled (one set)": fp,
            "+ notes, each kind on its own, the better": lambda E: np.maximum(fe(E), fn(E)),
            "+ notes, each kind on its own, the average": lambda E: (fe(E) + fn(E)) / 2,
            "+ notes, pooled, means taken off": lambda E: fc(centred(E, ms)),
            "+ notes, pooled, normalised to the reference voices": znormed(fp, cs),
            "+ notes, means off and normalised": znormed(lambda E: fc(centred(E, ms)), cs),
            "the recording, normalised (no notes)": znormed(fe, cs),
            "the recording + 3 commands heard at the speaker": _batch(enrol + learn),
            "the recording + notes + 3 speaker commands": _batch(pooled + learn),
            "recording + notes + 3 speaker commands, normalised": znormed(_batch(pooled + learn), cs),
        }
    tests = {s: [c for c in S[s]["test"] if (c["speech"] < vp.SHORT_S) == short] for s in S}
    E = {s: np.asarray([c["e"] for c in tests[s]]) for s in S if tests[s]}
    for n in (0, 3, NOTES):
        print(f"\nwith {n} voice notes each ({len(S)} people; commands {'under' if short else 'of at least'} 1.5 s):")
        fns = {s: methods(S[s], n) for s in S}
        for name in next(iter(fns.values())):
            if n == 0 and "notes" in name:
                continue
            own, others = [], []
            for s in S:
                for t in E:
                    (own if s == t else others).extend(fns[s][name](E[t]).tolist())
            rec, eer, _ = _rates(own, others)
            print(f"  {name:52s} own recognised {100 * rec:5.1f}% at 1 in 1000 others | equal error {100 * eer:4.1f}%"
                  f" ({len(own)} own, {len(others)} others)", flush=True)


def judged(out, labelled=8):
    """The rule Logos uses (voiceprint.Profile.weigh_notes): the notes count at the speaker only when the
    person's own labelled speaker commands say so. Each person: the recording, ten notes, ``labelled`` commands
    heard at the speaker; the rest of their commands are the test, everyone else's the others. With the
    strictness Logos sets. Then the same with a speaker that sounds less like the phone than the reference
    voices suggest (a shift the reference voices do not have, as in a real room): the case the rule is for."""
    np = _np()

    def score(samples, e):
        return _score(samples, e)
    vp.cosine = lambda a, b: float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9))
    vp.Profile._score = staticmethod(score)
    vp.scorer = lambda samples: (lambda f: (lambda e: float(f(np.asarray([e]))[0])))(_batch(samples))
    d = json.load(open(os.path.join(out, "notes.json")))
    S, cp, cs = d["speakers"], d["cohort"]["phone"], d["cohort"]["speaker"]
    room = _unit(np.random.default_rng(5).standard_normal(len(cs[0])))
    for shift in (0.0, 0.4, 0.8):
        def heard(e):
            return _unit(_unit(e) + shift * room).tolist()
        res = {}
        for mode in ("without the notes (today)", "the notes always", "the notes when the speaker's own samples say so"):
            own = [0, 0]
            fa = [0, 0]
            used = 0
            for s in S:
                cmds = S[s]["learn"] + S[s]["test"]
                p = vp.enrol(S[s]["enrol"], cp, speaker_cohort=cs)
                for i, c in enumerate(cmds[:labelled]):
                    p.add_speaker(heard(c["e"]), {"speech": c["speech"]}, "name", heard=f"{s}:{i}", now=1_700_000_000 + i * 30000)
                if not mode.startswith("without"):
                    for i, note in enumerate(S[s]["notes"]):
                        p.add_note(note["e"], note["pieces"], {"speech": note["speech"]}, heard=f"n{s}:{i}", now=1_700_000_000 + i * 40000)
                if mode == "the notes always":
                    p.speaker_notes = True
                    p.calibrate_speaker(cs)
                else:
                    p.weigh_notes(cs)
                used += bool(p.speaker_notes)
                for c in cmds[labelled:]:
                    own[0] += vp.identify({s: p}, heard(c["e"]), c["speech"], vp.SPEAKER, everyone=True)[0] == vp.ME
                    own[1] += 1
                for t in S:
                    if t != s:
                        for c in (S[t]["learn"] + S[t]["test"])[labelled:]:
                            fa[0] += vp.identify({s: p}, heard(c["e"]), c["speech"], vp.SPEAKER, everyone=True)[0] == vp.ME
                            fa[1] += 1
            res[mode] = (own, fa, used)
        print(f"\nthe speaker shifted by {shift} (0: as the reference voices), {labelled} labelled speaker commands each:")
        for mode, (own, fa, used) in res.items():
            print(f"  {mode:50s} own recognised {own[0]} of {own[1]} ({100 * own[0] / own[1]:.1f}%) | others taken "
                  f"{fa[0]} of {fa[1]} | notes used by {used} of {len(S)}", flush=True)


def notes(out):
    """Recognising the person in their own voice notes: each note against the print made of the recording and the
    notes before it, as the self-test does; everyone else's notes against the same print."""
    d = json.load(open(os.path.join(out, "notes.json")))
    S, cp = d["speakers"], d["cohort"]["phone"]
    for start in (0, 3, 6):
        own, others, product = [], [], [0, 0, 0, 0]
        for s in S:
            p = vp.enrol(S[s]["enrol"], cp)
            for i, note in enumerate(S[s]["notes"]):
                if i >= start:
                    thr = p.threshold_for(vp.NOTE)
                    sc = p.score(note["e"], vp.NOTE)
                    own.append(sc)
                    product[0] += sc >= thr
                    product[1] += 1
                    if i == len(S[s]["notes"]) - 1:
                        for t in S:
                            if t != s:
                                for other in S[t]["notes"]:
                                    o = p.score(other["e"], vp.NOTE)
                                    others.append(o)
                                    product[2] += o >= thr
                                    product[3] += 1
                p.add_note(note["e"], note["pieces"], {"speech": note["speech"]}, heard=f"{s}:{i}", now=1_700_000_000 + i * 40000)
                p.calibrate_notes(cp)
        rec, eer, _ = _rates(own, others)
        print(f"notes after the first {start}: own recognised {100 * rec:.1f}% at 1 in 1000 others, equal error {100 * eer:.1f}%"
              f" | with the strictness Logos sets: own {product[0]} of {product[1]}, others taken {product[2]} of {product[3]}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "collect":
        collect(sys.argv[2], sys.argv[3])
    elif cmd == "speaker":
        speaker(sys.argv[2])
        speaker(sys.argv[2], short=True)
    elif cmd == "judged":
        judged(sys.argv[2])
    elif cmd == "notes":
        notes(sys.argv[2])
    else:
        sys.exit(__doc__)
