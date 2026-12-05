"""iPhone (HEIC/HEIF) photos in the vault: a thumbnail, a JPEG copy the Vault screen opens, a JPEG the model reads,
and a JPEG for the web reader. The tests that decode a real HEIC need Pillow and pillow-heif (the dev extras, as in
the agent image); without them they are skipped."""
import base64
import io
import json
import sys
import types

import pytest

from gateway import vault_files as vf
from tests.unit.test_vault import fake_helper
from tests.unit.test_vault_files import NOW, M, Runner, keep, listing_text, meta_of  # noqa: F401 (fixtures below)
from tests.unit.test_vault_files import digest, fresh_caches, home, vault  # noqa: F401  pytest fixtures


def heic_bytes(size=(64, 48), colour=(200, 30, 30)):
    Image = pytest.importorskip("PIL.Image")
    pillow_heif = pytest.importorskip("pillow_heif")
    pillow_heif.register_heif_opener()
    buf = io.BytesIO()
    try:
        Image.new("RGB", size, colour).save(buf, "HEIF")
    except Exception as e:                                      # a pillow-heif built with no encoder
        pytest.skip(f"cannot write HEIC here: {e}")
    return buf.getvalue()


# ── the digest job (no real decoding: the helper is faked) ──────────────────────────────────

def test_a_heic_photo_gets_a_thumbnail_and_a_jpeg_copy_to_open(digest, vault, home, tmp_path):
    digest.VENV_PYTHON = fake_helper(tmp_path)
    heic = keep(vault, home, "IMG_0001.HEIC", b"\x00\x00\x00\x18ftypheic fake", "image/heic")
    png = keep(vault, home, "shot.png", b"\x89PNG one", "image/png")
    assert digest.thumbs() == 2 and digest.thumbs() == 0
    assert (home / "vault" / "thumbs" / f"{heic['id']}.jpg").read_bytes() == b"JPEGDATA"
    assert (home / "vault" / "previews" / f"{heic['id']}.jpg").read_bytes() == b"JPEGDATA"
    assert not (home / "vault" / "previews" / f"{png['id']}.jpg").exists()     # a PNG opens as it is
    assert meta_of(home, heic["id"])["preview"] is True and "preview" not in meta_of(home, png["id"])


def test_a_heic_photo_called_jpg_is_known_by_its_first_bytes(digest, vault, home, tmp_path):
    digest.VENV_PYTHON = fake_helper(tmp_path)
    m = keep(vault, home, "photo.jpg", b"\x00\x00\x00\x18ftypmif1 fake", "image/jpeg")
    digest.thumbs()
    assert (home / "vault" / "previews" / f"{m['id']}.jpg").exists() and meta_of(home, m["id"])["preview"] is True


def test_a_heic_photo_that_failed_before_heic_could_be_read_is_tried_once_more(digest, vault, home, tmp_path):
    heic = keep(vault, home, "IMG_0002.heic", b"\x00\x00\x00\x18ftypheic two", "image/heic")
    png = keep(vault, home, "bad.png", b"\x89PNG bad", "image/png")
    for m in (heic, png):
        on_disk = {**meta_of(home, m["id"]), "thumb": "failed"}
        (home / "vault" / "meta" / f"{m['id']}.json").write_text(json.dumps(on_disk))
    digest.VENV_PYTHON = fake_helper(tmp_path)
    assert digest.thumbs() == 1                                                   # the HEIC, not the PNG
    assert (home / "vault" / "thumbs" / f"{heic['id']}.jpg").exists()
    digest.VENV_PYTHON = fake_helper(tmp_path, fail=True)
    again = keep(vault, home, "IMG_0003.heic", b"\x00\x00\x00\x18ftypheic three", "image/heic")
    digest.thumbs()
    assert meta_of(home, again["id"])["thumb"] == "failed-heif"
    digest.VENV_PYTHON = fake_helper(tmp_path)
    assert digest.thumbs() == 0                                                   # not tried again every run


def test_purge_removes_the_jpeg_copy_too(digest, vault, home, tmp_path):
    digest.VENV_PYTHON = fake_helper(tmp_path)
    m = keep(vault, home, "IMG_0004.heic", b"\x00\x00\x00\x18ftypheic four", "image/heic")
    digest.thumbs()
    digest.purge(meta_of(home, m["id"]))
    assert not (home / "vault" / "previews" / f"{m['id']}.jpg").exists()


def test_a_heic_photo_kept_before_is_read_again_as_a_photo(digest, vault, home):
    m = keep(vault, home, "IMG_0005.heic", b"\x00\x00\x00\x18ftypheic five", "image/heic")
    old = {**meta_of(home, m["id"]), "state": "done", "note": "brain/files/x.md"}          # read as "not read yet"
    (home / "vault" / "meta" / f"{m['id']}.json").write_text(json.dumps(old))
    assert [p["id"] for p in digest.pending()] == [m["id"]]
    seen = []
    digest.read_image = lambda meta, conf: (seen.append(meta["id"]), ("IMG", "## What it says\n\nA cat"))[1]
    assert digest.run(("http://x", "m", "k")) == [m["id"]]
    assert seen == [m["id"]] and meta_of(home, m["id"])["read_as"] == "image"
    assert digest.pending() == []                                                # once


def test_without_a_heic_reader_the_photo_is_not_sent_to_the_model_raw(digest, vault, home, tmp_path):
    digest.VENV_PYTHON = str(tmp_path / "absent")
    m = keep(vault, home, "IMG_0006.heic", b"\x00\x00\x00\x18ftypheic six", "image/heic")
    with pytest.raises(ValueError, match="HEIC"):
        digest.image_url(home / "vault" / m["path"], "image/heic")


# ── real decoding (Pillow + pillow-heif) ─────────────────────────────────────────────────────

def test_the_helper_turns_a_real_heic_into_a_jpeg(digest, vault, home):
    data = heic_bytes((640, 480))
    m = keep(vault, home, "IMG_0007.HEIC", data, "image/heic")
    digest.VENV_PYTHON = sys.executable
    small = base64.b64decode(digest.helper("image", home / "vault" / m["path"], 320)["jpeg"])
    from PIL import Image
    with Image.open(io.BytesIO(small)) as im:
        assert im.format == "JPEG" and max(im.size) == 320
    assert digest.thumbs() == 1
    assert (home / "vault" / "previews" / f"{m['id']}.jpg").read_bytes()[:3] == b"\xff\xd8\xff"
    url = digest.image_url(home / "vault" / m["path"], "image/heic")
    assert url.startswith("data:image/jpeg;base64,")


def test_the_web_reader_gets_a_heic_photo_as_a_jpeg(vault, home):
    data = heic_bytes()
    m = keep(vault, home, "IMG_0008.heic", data, "image/heic")
    sent = {}

    class Reply(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def opener(req, timeout=0):
        sent.update(name=req.get_header("X-file-name"), data=req.data)
        return Reply(b'{"ref": "att_' + b"0" * 32 + b'"}')

    assert vault.stage_picture(m["id"], "http://reader.invalid/attachment", "t", str(home), opener) == "att_" + "0" * 32
    assert sent["name"] == "IMG_0008.jpg" and sent["data"][:3] == b"\xff\xd8\xff"


# ── the Vault screen ─────────────────────────────────────────────────────────────────────────

def _heic_meta(**kw):
    return M(name="IMG_0009.HEIC", mime="image/heic", path="files/2026/11/a1b2c3d4e5f6.heic", **kw)


def test_opening_a_heic_photo_shows_its_jpeg_copy_and_download_gives_the_original():
    def out(argv):
        script = argv[-1]
        if "previews" in script:
            return b"\xff\xd8\xff JPEG COPY"
        if "P=files/2026/11/a1b2c3d4e5f6.heic" in argv:
            return b"HEIC ORIGINAL"
        return listing_text(_heic_meta(preview=True))
    rt = types.SimpleNamespace(runner=Runner(out))
    f = vf.read_file(rt, "robin", "a1b2c3d4e5f6", download=False)
    assert f == {"data": b"\xff\xd8\xff JPEG COPY", "name": "IMG_0009.jpg", "type": "image/jpeg", "inline": True}
    assert "ID=a1b2c3d4e5f6" in rt.runner.calls[-1][0] and "a1b2c3d4e5f6" not in rt.runner.calls[-1][0][-1]
    f = vf.read_file(rt, "robin", "a1b2c3d4e5f6")
    assert f["data"] == b"HEIC ORIGINAL" and f["name"] == "IMG_0009.HEIC" and not f["inline"]


def test_a_heic_photo_with_no_jpeg_copy_yet_is_downloaded_as_it_is():
    def out(argv):
        if "previews" in argv[-1]:
            return b""
        if "P=files/2026/11/a1b2c3d4e5f6.heic" in argv:
            return b"HEIC ORIGINAL"
        return listing_text(_heic_meta())
    rt = types.SimpleNamespace(runner=Runner(out))
    f = vf.read_file(rt, "robin", "a1b2c3d4e5f6", download=False)
    assert f["data"] == b"HEIC ORIGINAL" and not f["inline"]


def test_a_pdf_is_opened_without_looking_for_a_copy():
    rt = types.SimpleNamespace(runner=Runner(lambda argv: b"PDF" if "P=files/2026/11/a1b2c3d4e5f6.pdf" in argv else listing_text(M())))
    vf.read_file(rt, "robin", "a1b2c3d4e5f6", download=False)
    assert not any("previews" in argv[-1] for argv, _ in rt.runner.calls)
