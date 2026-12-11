"""Does a model fit this PC (gateway/model_fit.py, 11 Dec): what the watcher says the machine has, checked; the rating
from sizes; what the shelf is sorted by; which files of a project to offer first."""
import pytest

from gateway import model_fit as mf

G = mf.GIB


def pc(card_gb=None, memory_gb=None, disk_gb=None, **more):
    gpus = [] if card_gb in (None, 0) else [{"name": "Example card", "memory": None if card_gb == "?" else int(card_gb * G)}]
    return {"gpus": gpus, "memory": memory_gb * G if memory_gb else None, "disk_free": disk_gb * G if disk_gb is not None else None, "threads": 8, **more}


def test_the_estimate_is_the_files_the_window_and_a_gigabyte():
    assert mf.window_bytes(0) == 0 and mf.needed(10 * G) == 11 * G                       # no window: the file and the working room
    # 65,536 numbers a token at 8.5 bits: 69,632 bytes a token.
    assert mf.window_bytes(1000) == 69_632_000 and mf.window_bytes(1000, "f16") == 131_072_000 and mf.window_bytes(1000, "q4_0") == 36_864_000
    assert mf.window_bytes(1000, "q8_0", kv=40_960) == 43_520_000                        # the file's own figure, when Logos has read it
    assert mf.window_bytes(1000, "nonsense") == mf.window_bytes(1000, "q8_0")
    assert mf.needed(10 * G, G, 1000) == 11 * G + 69_632_000 + G
    assert mf.spare_memory(64 * G) == 48 * G and mf.spare_memory(8 * G) == 4 * G and mf.spare_memory(2 * G) == 0 and mf.spare_memory(None) is None


# size GB, picture GB, window, the PC -> code. A window of 135,168 tokens costs 135,168 x 65,536 x 8.5 / 8 = 8.77 GiB;
# one of 32,768, 2.13 GiB.
CASES = [
    (4, 0, 0, pc(8, 16), "gpu"),                       # 5 GiB needed, 8 on the card
    (7, 0, 0, pc(8, 16), "gpu"),                       # 8 needed, 8 there: just
    (7, 0.1, 0, pc(8, 16), "split"),                   # a little over the card: the rest in memory (12 spare)
    (4, 1, 135168, pc(8, 16), "split"),                # the window is what does not fit: 14.8 needed
    (4, 1, 32768, pc(8, 16), "split"),                 # a smaller window: 8.13 needed, an eighth over the card
    (4, 0.5, 32768, pc(8, 16), "gpu"),                 # and with a smaller picture part it fits: 7.63
    (20, 1, 135168, pc(16, 64), "split"),              # 30.8 needed; 16 + 48 spare
    (20, 1, 135168, pc(16, 16), "large"),              # 16 + 12 spare is not enough
    (20, 1, 135168, pc(24, 16), "split"),              # 24 + 12
    (20, 1, 0, pc(24, 16), "gpu"),
    (90, 0, 0, pc(24, 64), "large"),
    (4, 0, 0, pc(0, 16), "cpu"),                       # no card: the memory that can be spared (12)
    (12, 0, 0, pc(0, 16), "large"),
    (4, 0, 0, pc(0, None), "unknown"),                 # no card, memory not said
    (4, 0, 0, pc("?", 64), "unknown"),                 # a card whose memory could not be read
    (4, 0, 0, pc(8, None), "gpu"),                     # fits the card: the memory does not matter
    (12, 0, 0, pc(8, None), "unknown"),                # over the card, and the memory was not said
    (4, 0, 0, None, "unknown"), (4, 0, 0, {}, "unknown"),
]


@pytest.mark.parametrize("size, picture, window, hw, code", CASES)
def test_a_model_is_rated_from_sizes(size, picture, window, hw, code):
    fit = mf.rate(int(size * G), int(picture * G), window, hw)
    assert fit["code"] == code, fit
    assert fit["needed"] == mf.needed(int(size * G), int(picture * G), window)
    assert fit["words"] == {"gpu": "Fits the graphics card", "split": "Fits, partly on the processor: slower",
                            "cpu": "Fits on the processor: slow", "large": "Too large", "unknown": "Not known yet"}[code]


def test_the_largest_card_counts_and_its_free_memory_does_not():
    two = {"gpus": [{"name": "Small", "memory": 2 * G}, {"name": "Large", "memory": 12 * G, "free": G}], "memory": 32 * G}
    assert mf.card_memory(two) == 12 * G and mf.rate(10 * G, 0, 0, two)["code"] == "gpu"      # loaded now or not: what it has
    assert mf.card_memory({"gpus": []}) == 0 and mf.card_memory(None) is None and mf.card_memory({"gpus": [{"name": "x", "memory": None}]}) is None


def test_before_the_pc_has_said_what_it_has_a_file_is_compared_with_what_it_runs():
    here = [20 * G, 17 * G]
    assert mf.rate(int(2.5 * G), 0, 0, None, here=here) == {"code": "like", "words": "No larger than a model this PC runs now", "needed": int(3.5 * G)}
    assert mf.rate(21 * G, 0, 0, None, here=here)["code"] == "like"                           # within a twentieth
    big = mf.rate(60 * G, 0, 0, None, here=here)
    assert big["code"] == "larger" and big["words"] == "3.0x the largest model this PC runs now: it may not fit"
    assert mf.rate(60 * G, 0, 0, None, here=[])["code"] == "unknown"                          # nothing to compare with
    assert mf.rate(60 * G, 0, 0, pc(24, 32), here=here)["code"] == "large"                    # the hardware, once known, decides


def test_a_download_the_disk_has_no_room_for_says_so():
    assert "no_room" not in mf.rate(4 * G, 0, 0, pc(8, 16, 10), download=4 * G)
    assert mf.rate(4 * G, 0, 0, pc(8, 16, 5), download=4 * G)["no_room"] is True               # 2 GiB are left free
    assert "no_room" not in mf.rate(4 * G, 0, 0, pc(8, 16, None), download=4 * G)             # not said: not claimed
    assert "no_room" not in mf.rate(4 * G, 0, 0, pc(8, 16, 1))                                # a model already there


def test_hardware_is_cut_to_bounded_numbers_and_plain_names():
    assert mf.hardware(None) is None and mf.hardware("x") is None and mf.hardware([1]) is None
    assert mf.hardware({}) == {"gpus": [], "memory": None, "disk_free": None, "threads": None}
    got = mf.hardware({"gpus": [{"name": "  NVIDIA GeForce RTX 4060 Ti\t(16 GB) ", "memory": 17_171_480_576, "free": 99 * G},
                                {"memory": 8 * G}, {"name": "x" * 200}, {"name": "<script>", "memory": 12}, 5, {}],
                       "memory": 68_600_000_000.7, "disk_free": 0, "threads": "24", "host": "example.org"})
    assert got == {"gpus": [{"name": "NVIDIA GeForce RTX 4060 Ti (16 GB)", "memory": 17_171_480_576, "free": None},   # more free than it has: not kept
                            {"name": "Graphics card", "memory": 8 * G, "free": None},
                            {"name": "x" * 60, "memory": None, "free": None},
                            {"name": "script", "memory": None, "free": None}],
                   "memory": 68_600_000_000, "disk_free": 0, "threads": None}
    for bad in (True, -1, 2 ** 70, float("inf"), float("nan"), "8", None, [8]):
        assert mf.hardware({"memory": bad, "threads": bad, "disk_free": bad, "gpus": [{"name": "a", "memory": bad}]}) == {
            "gpus": [{"name": "a", "memory": None, "free": None}], "memory": None, "disk_free": None, "threads": None}, bad
    assert len(mf.hardware({"gpus": [{"name": f"card {i}", "memory": G} for i in range(10)]})["gpus"]) == mf.MAX_GPUS
    assert mf.hardware(got) == got                                                            # read back from the file: the same


def test_the_shelf_order_is_best_fit_first():
    fits = {"whole-big": {"code": "gpu", "needed": 14 * G}, "whole-small": {"code": "gpu", "needed": 6 * G},
            "part-little": {"code": "split", "needed": 18 * G}, "part-much": {"code": "split", "needed": 40 * G},
            "unknown": {"code": "unknown", "needed": 1}, "too-large": {"code": "large", "needed": 99 * G}, "like": {"code": "like", "needed": 1}}
    order = sorted(fits, key=lambda k: mf.sort_key(fits[k], list(fits).index(k)))
    assert order == ["whole-big", "whole-small", "part-little", "part-much", "like", "unknown", "too-large"]
    assert mf.rank({"code": "nonsense"}) > mf.rank({"code": "large"})


def files(*rows):
    return [{"file": f"M-{q}.gguf", "quant": q, "size": int(gb * G), "in_parts": parts} for q, gb, parts in rows]


PROJECT = files(("UD-IQ2_M", 2, False), ("Q3_K_M", 3, False), ("Q4_K_S", 3.8, False), ("Q4_K_M", 4, False), ("Q5_K_M", 5, False),
                ("Q6_K", 6, False), ("Q8_0", 8, False), ("Q8_0", 8.5, True), ("BF16", 16, False))


@pytest.mark.parametrize("hw, want", [
    (pc(24, 64), ["M-Q8_0.gguf", "M-Q6_K.gguf", "M-Q4_K_M.gguf"]),          # all fit: the largest, the next, and the usual middle
    (pc(8, 32), ["M-Q6_K.gguf", "M-Q5_K_M.gguf", "M-Q4_K_M.gguf"]),         # 7 GiB of room: Q6_K is the largest that fits
    (pc(5, 32), ["M-Q4_K_M.gguf", "M-Q4_K_S.gguf"]),                        # 4 GiB of room
    (pc(4, 32), ["M-Q3_K_M.gguf"]),                                         # 3 GiB of room: the one file that fits the card
    (pc(2, 32), ["M-Q4_K_M.gguf", "M-Q4_K_S.gguf", "M-Q3_K_M.gguf"]),       # none fits the card: the middle one and the smallest, partly
    (None, ["M-Q4_K_M.gguf"]),                                              # not known: the usual one alone
    (pc(0, 4), []),                                                         # nothing fits at all: nothing is recommended
])
def test_two_or_three_files_of_a_project_are_offered_first(hw, want):
    got = mf.recommend(PROJECT, lambda m: mf.rate(m["size"], 0, 0, hw))
    assert got == want
    assert all("IQ2" not in f and "BF16" not in f and "00001" not in f for f in got)      # never the extremes, never one in parts


# ── the first model of a newly linked PC (11 Dec) ───────────────────────────

def _row(mid, size_gb, code, needed_gb=None, **fit):
    return {"id": mid, "size": int(size_gb * 2 ** 30), "have": False,
            "fit": {"code": code, "needed": int((needed_gb or size_gb) * 2 ** 30), **fit}}


def test_the_first_offer_waits_then_takes_the_best_fit_and_falls_back_to_the_smallest():
    from gateway.model_fit import first_offer, FIRST_WAIT
    unknown = [_row("big", 36, "unknown"), _row("small", 3, "unknown"), _row("mid", 8, "unknown")]
    assert first_offer(unknown, False, None) == {"state": "waiting", "id": None}        # the PC has not called
    assert first_offer(unknown, False, 0) == {"state": "waiting", "id": None}
    assert first_offer(unknown, False, FIRST_WAIT - 1) == {"state": "waiting", "id": None}
    assert first_offer(unknown, False, FIRST_WAIT) == {"state": "fallback", "id": "small"}   # never "big", the first kept
    assert first_offer(unknown, True, 0) == {"state": "fallback", "id": "small"}        # it said, without the figure needed
    assert 30 <= FIRST_WAIT <= 300
    rated = [_row("big", 36, "split", 41), _row("small", 3, "gpu", 6), _row("mid", 8, "gpu", 13), _row("huge", 90, "large", 99)]
    assert first_offer(rated, True, 0) == {"state": "ready", "id": "mid"}               # the largest that fits the card
    assert first_offer(rated, True, 9999) == {"state": "ready", "id": "mid"}
    assert first_offer([_row("big", 36, "split", 41), _row("mid", 8, "split", 13)], True, 0)["id"] == "mid"   # the least on the processor
    assert first_offer([_row("b", 9, "cpu", 13), _row("a", 3, "cpu", 6)], True, 0)["id"] == "a"   # on a processor, the smallest
    assert first_offer([_row("huge", 90, "large", 99)], True, 0) == {"state": "none", "id": None}
    # A model the PC's disk has no room for is not the one offered; one it has already is not either.
    assert first_offer([_row("mid", 8, "gpu", 13, no_room=True), _row("small", 3, "gpu", 6)], True, 0)["id"] == "small"
    assert first_offer([{**_row("mid", 8, "gpu", 13), "have": True}, _row("small", 3, "gpu", 6)], True, 0)["id"] == "small"
    assert first_offer([], False, FIRST_WAIT) == {"state": "fallback", "id": None}
