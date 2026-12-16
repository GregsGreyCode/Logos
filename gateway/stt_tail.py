"""Watching the end of a request for what is clearly not the person going on (speaker test ``tv_end``, 16 Dec).

Home Assistant decides when the person has finished, and a TV that talks keeps it listening for up to about 15
seconds (docs/voice.md, "A TV that keeps the speaker listening: Logos ends it"). This is the part that runs in the
speech-to-text container, on the audio as it arrives, and it only measures. It finds what :class:`gateway.stt.Turn`
finds, a pause after the request (0.4 s, 20 dB under the request's loud level), and then keeps watching: when
everything since the start of that pause has stayed at least ``quieter_db`` under the request's loud level (its
loudest 0.2 s, as :func:`gateway.stt.find_trim` judges the rest) for ``quiet_s`` seconds, that pause is reported once:
``(samples, seconds)``, with the same ``samples`` the words so far were made for at that pause.

It decides nothing. Whether to end the turn is the dashboard's (gateway/voice_tv_end.py: the switch, whether the TV is
on, whether the words so far read as finished), asked by the Home Assistant integration. A louder moment after the
pause (the person going on, or the TV getting louder) drops the pause; the next one is looked for.

Stdlib and numpy only. No words, no voices, nothing kept but levels.
"""
from __future__ import annotations

from typing import Any, List, Optional, Tuple

#: Everything since the start of the pause stays this far under the request for this long, or nothing is reported.
#: Home Assistant's own "relaxed" wait is 1.25 s of silence (its default 0.7 s), and the household chose relaxed
#: because shorter cut commands off. This rule accepts a TV's speech as "not the person", which silence detection
#: does not, so it waits longer than relaxed does: 2.0 s. A person who stops for two seconds with the TV audible
#: and then goes on is cut off; that is the price, and why the switch is off until it is tried.
TV_END_QUIET_S = 2.0
#: The route's own floor for the figure it is sent (a little under, for rounding): never trust the container alone.
TV_END_QUIET_MIN_S = 1.9
#: The loudest 0.2 s of the tail, as :data:`gateway.stt.TRIM_QUIETER_DB` (15 dB) says it for the trim.
PEAK_S = 0.2


class TailWatch:
    """One turn's audio as it arrives (16 kHz, 16-bit, mono). ``watch``: a :class:`gateway.stt.Pauses` made with the
    same pause length as the turn's :class:`gateway.stt.Turn`, so both find the same pauses and give the same
    ``samples``. Keeps one level per 20 ms, nothing else."""

    def __init__(self, watch: Any, frame_s: float, keep_after_s: float, quieter_db: float,
                 quiet_s: float = TV_END_QUIET_S, rate: int = 16000):
        self._watch = watch
        self._size = int(rate * frame_s)
        self._frame_s = frame_s
        self._keep = round(keep_after_s / frame_s)
        self._peak = max(1, round(PEAK_S / frame_s))
        self._quieter = quieter_db
        self._need = round(quiet_s / frame_s)
        self._left = b""
        self._power: List[float] = []            # the power of each frame since the start of the turn
        self._cand: Optional[dict] = None

    def add(self, pcm: bytes) -> List[Tuple[int, float]]:
        """More audio. The pauses that have just stayed clearly quiet long enough: ``(samples, seconds quiet)``."""
        import numpy as np
        data = self._left + pcm
        n = len(data) // (2 * self._size)
        self._left = data[n * 2 * self._size:]
        out: List[Tuple[int, float]] = []
        if not n:
            return out
        x = np.frombuffer(data[:n * 2 * self._size], dtype="<i2").astype(np.float64) / 32768.0
        powers = np.mean(x.reshape(n, self._size) ** 2, axis=1)
        for p in powers.tolist():
            self._power.append(p)
            frames = len(self._power)
            if self._watch.step(10 * _log10(p)) and self._cand is None:
                start = frames - self._watch.pause
                self._cand = {"start": start, "limit": 10 ** ((self._watch.loud - self._quieter) / 10),
                              "upto": (start + min(self._watch.pause, self._keep)) * self._size}
            c = self._cand
            if c is None:
                continue
            lo = max(c["start"], frames - self._peak)
            if sum(self._power[lo:frames]) / self._peak > c["limit"] and frames - c["start"] >= self._peak:
                self._cand = None                # louder again: the person going on, or the TV: not this pause
            elif frames - c["start"] >= self._need:
                out.append((c["upto"], (frames - c["start"]) * self._frame_s))
                self._cand = None
        return out


def _log10(p: float) -> float:
    import math
    return math.log10(p + 1e-12)
