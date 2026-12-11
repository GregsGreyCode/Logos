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
    # 11 Dec: a model can have four fifths of the memory (it was three quarters), and never the last 4 GiB.
    assert mf.spare_memory(64 * G) == 64 * G - 64 * G // 5 and mf.spare_memory(40 * G) == 32 * G and mf.spare_memory(20 * G) == 16 * G
    assert mf.spare_memory(16 * G) == 12 * G and mf.spare_memory(8 * G) == 4 * G and mf.spare_memory(2 * G) == 0 and mf.spare_memory(None) is None


# size GB, picture GB, window, the PC -> code. A window of 135,168 tokens costs 135,168 x 65,536 x 8.5 / 8 = 8.77 GiB;
# one of 32,768, 2.13 GiB.
CASES = [
    (4, 0, 0, pc(8, 16), "gpu"),                       # 5 GiB needed, 8 on the card
    (7, 0, 0, pc(8, 16), "gpu"),                       # 8 needed, 8 there: just
    (7, 0.1, 0, pc(8, 16), "split"),                   # a little over the card: the rest in memory (12 spare)
    (4, 1, 135168, pc(8, 16), "split"),                # the window is what does not fit: 14.8 needed
    (4, 1, 32768, pc(8, 16), "split"),                 # a smaller window: 8.13 needed, an eighth over the card
    (4, 0.5, 32768, pc(8, 16), "gpu"),                 # and with a smaller picture part it fits: 7.63
    (20, 1, 135168, pc(16, 64), "split"),              # 30.8 needed; 16 + 51 spare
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


# ── a mixture of experts with its experts in memory (11 Dec) ────────────────

EXPERTS = "Fits the card, with experts in memory"


def test_a_mixture_of_experts_that_runs_split_is_marked_as_fitting_well():
    # 20 GiB and a full window: 30.8 needed, on a 16 GB card with 51 GiB of memory to spare.
    fit = mf.rate(20 * G, G, 135168, pc(16, 64), experts=True)
    assert fit == {"code": "split", "well": True, "words": EXPERTS, "needed": mf.needed(20 * G, G, 135168)}
    assert mf.WORDS["experts"] == EXPERTS and "experts" not in mf.ORDER                 # words, not a rating of its own
    # A dense model split the same way is not: partly on the processor, slower.
    dense = mf.rate(20 * G, G, 135168, pc(16, 64))
    assert dense == {"code": "split", "words": "Fits, partly on the processor: slower", "needed": fit["needed"]}
    assert mf.rate(20 * G, G, 135168, pc(16, 64), experts=False) == dense
    # However little of it the card holds, and up to the last byte the card and the memory hold between them.
    assert mf.rate(20 * G, G, 135168, pc(4, 64), experts=True)["well"] is True
    edge = mf.rate(27 * G, 0, 0, pc(16, 16), experts=True)                              # 28 needed; 16 + 12 to spare
    assert edge["code"] == "split" and edge["well"] is True
    over = mf.rate(27 * G + 1, 0, 0, pc(16, 16), experts=True)
    assert over["code"] == "large" and "well" not in over and over["words"] == "Too large"
    just = mf.rate(15 * G + 1, 0, 0, pc(16, 64), experts=True)                          # a byte over the card
    assert just["code"] == "split" and just["well"] is True
    # The disk is still said: no room for the download.
    assert mf.rate(20 * G, G, 135168, pc(16, 64, 5), experts=True, download=21 * G) == {**fit, "no_room": True}


@pytest.mark.parametrize("size, hw, code", [
    (15, pc(16, 64), "gpu"),                           # whole on the card: said as that, nothing kept in memory
    (20, pc(0, 64), "cpu"),                            # no card: on the processor, slow, experts or not
    (90, pc(16, 64), "large"),
    (20, pc(16, None), "unknown"),                     # over the card, and the memory was not said
    (20, pc("?", 64), "unknown"),
    (20, None, "unknown"),
])
def test_only_a_split_mixture_of_experts_is_marked(size, hw, code):
    fit = mf.rate(size * G, 0, 0, hw, experts=True)
    assert fit == mf.rate(size * G, 0, 0, hw) and fit["code"] == code and "well" not in fit
    here = mf.rate(20 * G, 0, 0, None, here=[20 * G], experts=True)                     # compared with what runs: not marked either
    assert here["code"] == "like" and "well" not in here


def test_what_fits_well_is_sorted_with_what_fits_the_card_largest_first():
    well = lambda gb: {"code": "split", "well": True, "needed": gb * G}
    fits = {"dense-part-little": {"code": "split", "needed": 18 * G}, "whole-mid": {"code": "gpu", "needed": 13 * G},
            "experts-big": well(41), "whole-small": {"code": "gpu", "needed": 6 * G}, "experts-small": well(20),
            "whole-big": {"code": "gpu", "needed": 15 * G}, "dense-part-much": {"code": "split", "needed": 40 * G},
            "experts-smaller-than-whole": well(14), "too-large": {"code": "large", "needed": 99 * G}}
    order = sorted(fits, key=lambda k: mf.sort_key(fits[k], list(fits).index(k)))
    assert order == ["experts-big", "experts-small", "whole-big", "experts-smaller-than-whole", "whole-mid", "whole-small",
                     "dense-part-little", "dense-part-much", "too-large"]
    # A dense model split sorts after all of them, though it needs less than the mixture of experts ahead of it.
    assert mf.sort_key(fits["dense-part-little"]) > mf.sort_key(fits["experts-big"])
    assert mf.sort_key(well(10), 1) > mf.sort_key({"code": "gpu", "needed": 10 * G}, 0)   # the same size: as declared
    assert mf.rank(well(10)) == mf.rank({"code": "split"})                              # the rating itself is unchanged


def test_the_owners_pc_runs_its_35b_well():
    """11 Dec: a 16 GB card, 64 GB of memory, the 35B at Q4_K_M (22.1 GB, a 0.9 GB picture part, 40,960 numbers a
    token) with a 135,168-token window, experts of 25 layers in memory."""
    hw = mf.hardware({"gpus": [{"name": "Example Graphics 16", "memory": 16 * G - 2 ** 24}], "memory": 64 * G - 2 ** 27, "threads": 24})
    fit = mf.rate(22_134_528_992, 902_822_624, 135168, hw, kv=40_960, experts=True)
    assert fit["code"] == "split" and fit["well"] is True and fit["words"] == EXPERTS and 27 * G < fit["needed"] < 29 * G
    assert mf.rate(22_134_528_992, 902_822_624, 135168, hw, kv=40_960)["words"] == "Fits, partly on the processor: slower"
    nine = mf.rate(7_458_301_152, 921_705_024, 65536, hw)                               # a 9B whole on the card
    assert nine["code"] == "gpu" and mf.sort_key(fit) < mf.sort_key(nine)               # no longer passed over for it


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


def test_a_found_file_marked_as_fitting_well_is_still_recommended_as_one_that_runs_partly():
    """Whether a found file is a mixture of experts is not known, so none is rated as one; were one marked, the
    recommendation reads the rating alone and is as before."""
    plain = mf.recommend(PROJECT, lambda m: mf.rate(m["size"], 0, 0, pc(2, 32)))
    assert mf.recommend(PROJECT, lambda m: mf.rate(m["size"], 0, 0, pc(2, 32), experts=True)) == plain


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
    # 11 Dec: a mixture of experts that runs well split counts with what fits the card, and the largest of them is offered.
    assert first_offer(rated + [_row("experts", 21, "split", 28, well=True)], True, 0)["id"] == "experts"
    assert first_offer(rated + [_row("experts", 5, "split", 9, well=True)], True, 0)["id"] == "mid"
    assert first_offer(rated + [_row("experts", 21, "split", 28, well=True, no_room=True)], True, 0)["id"] == "mid"
    assert first_offer([_row("b", 9, "cpu", 13), _row("a", 3, "cpu", 6)], True, 0)["id"] == "a"   # on a processor, the smallest
    assert first_offer([_row("huge", 90, "large", 99)], True, 0) == {"state": "none", "id": None}
    # A model the PC's disk has no room for is not the one offered; one it has already is not either.
    assert first_offer([_row("mid", 8, "gpu", 13, no_room=True), _row("small", 3, "gpu", 6)], True, 0)["id"] == "small"
    assert first_offer([{**_row("mid", 8, "gpu", 13), "have": True}, _row("small", 3, "gpu", 6)], True, 0)["id"] == "small"
    assert first_offer([], False, FIRST_WAIT) == {"state": "fallback", "id": None}


# ── the window the agents need (11 Dec) ─────────────────────────────────────

def test_the_numbers_shared_with_other_modules_agree():
    from gateway import agent_runtime, local_models
    assert mf.REPLY_ROOM == local_models.REPLY_RESERVE and mf.SHARE == local_models.AUTO_SHARE
    assert mf.COMPRESS_AT == agent_runtime.COMPRESS_AT == 0.8


def test_hermes_summarises_at_the_share_of_the_context_never_under_the_floor_and_capped_when_the_floor_binds():
    assert mf.summary_trigger(118_784) == 95_027                  # 0.8 x the context
    assert mf.summary_trigger(200_000) == 160_000
    assert mf.summary_trigger(64_512) == 54_835                   # the 64,000 floor binds, so 85% of the context
    assert mf.summary_trigger(78_000) == 64_000                   # the floor, under the cap
    assert mf.summary_trigger(100_000, 0.5) == 75_000             # a share under 75% is raised to it for a context under 512k
    assert mf.summary_trigger(600_000, 0.5) == 300_000


@pytest.mark.parametrize("fixed, context_min, context_comfortable, window_min, window_comfortable, window_min_2", [
    (49_000, 67_584, 81_920, 83_968, 98_304, 90_112),
    (54_000, 73_728, 88_064, 90_112, 104_448, 98_304),
    (25_000, 64_512, 64_512, 80_896, 80_896, 86_016),       # the household's full prompt: hermes's own minimum context decides
])
def test_the_window_needed_for_a_fixed_prompt(fixed, context_min, context_comfortable, window_min, window_comfortable, window_min_2):
    n = mf.window_need(fixed)
    assert (n["context_min"], n["context_comfortable"], n["window_min"], n["window_comfortable"]) == \
        (context_min, context_comfortable, window_min, window_comfortable)
    assert n["rules"]["compress_at"] == 0.8 and n["rules"]["least"] == 64_000
    assert mf.room_before_summary(n["context_min"], fixed) >= mf.TURN_ROOM
    assert mf.room_before_summary(n["context_min"] - 1024, fixed) < mf.TURN_ROOM or n["context_min"] == 64_512
    assert mf.room_before_summary(n["context_comfortable"], fixed) >= mf.CONVERSATION_ROOM
    assert mf.window_need(fixed, slots=2)["window_min"] == window_min_2 and mf.window_need(0) == {}


def test_room_before_summary_at_todays_window():
    assert mf.room_before_summary(118_784, 49_000) == 46_027
    assert mf.room_before_summary(118_784, 54_000) == 41_027
    assert mf.room_before_summary(118_784, 25_000) == 70_027
    assert mf.room_before_summary(118_784, 99_000) == 0
    assert mf.room_before_summary(118_784, 54_000, 0.5) == 35_088          # at hermes's raised minimum of 75%


def test_window_marks():
    n = mf.window_need(49_000)
    assert [mf.window_mark(w, n) for w in (32_768, 65_536, 83_967, 83_968, 98_303, 98_304, 135_168)] == \
        ["small", "small", "small", "tight", "tight", "ok", "ok"]
    assert mf.window_mark(32_768, None) == "" and mf.window_mark(0, n) == "" and mf.window_mark(32_768, {}) == ""
    assert mf.window_mark(60_000, n, "context") == "small" and mf.window_mark(70_000, n, "context") == "tight"


def test_the_first_offer_prefers_a_window_big_enough_and_says_when_none_is():
    rows = [{**_row("old", 8, "gpu", 13), "window_mark": "small"}, {**_row("new", 4, "gpu", 6), "window_mark": "ok"}]
    assert mf.first_offer(rows, True, 0) == {"state": "ready", "id": "new"}      # a smaller model, but a window that works
    only_small = [{**_row("old", 8, "gpu", 13), "window_mark": "small"}, {**_row("b", 4, "gpu", 6), "window_mark": "small"}]
    assert mf.first_offer(only_small, True, 0) == {"state": "ready", "id": "old", "small": True}
    assert mf.first_offer([_row("a", 8, "gpu", 13)], True, 0) == {"state": "ready", "id": "a"}
