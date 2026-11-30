"""The Logos embedder: text in, vectors out, for the vault's search by meaning (F47 phase 2).

Agents send pieces of the notes about the files people sent them, and their search words, and get vectors
back. The endpoint has the shape of OpenAI's ``POST /v1/embeddings``, plus one optional field,
``input_type`` (``query`` or ``document``), because small retrieval models want a query worded differently
from a passage.

Where the vectors are made (decision 30 Nov: on this machine's CPU for now, on the AI PC later):

- **here** (the default): BAAI bge-small-en-v1.5 on the CPU, with onnxruntime. Loaded on first use and
  dropped after a quiet spell, so an idle service holds almost no memory.
- **another machine at home**: with ``EMBED_URL`` set (gateway/embed_host.py reads it from
  ``~/.config/logos/embed``), each request is passed to that machine's OpenAI-style ``/v1/embeddings``
  (llama.cpp, llama-swap, text-embeddings-inference…). Only a private address is accepted: the brain stays
  local, no cloud service ever sees what is in a vault.

Agents always talk to this service, so moving the embedder needs no change to any sandbox. Nothing is kept
or logged: a log line has how many pieces and how long, never the words. Stdlib only apart from onnxruntime,
tokenizers and numpy, imported on the first request made here, so the HTTP side is tested without them.
"""
from __future__ import annotations

import ipaddress
import json
import os
import sys
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable, List, Optional, Sequence, Tuple

PATH = "/v1/embeddings"
PORT = 8108
MAX_INPUTS = 64
MAX_CHARS = 8000                         # one piece; longer is cut (the model reads 512 tokens anyway)
MAX_BODY = 2 * 1024 * 1024
LOCAL_MODEL = "bge-small-en-v1.5"
# bge v1.5: a search is worded as an instruction; passages are sent as they are.
BGE_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "

Embed = Callable[[Sequence[str]], List[List[float]]]


class BadRequest(Exception):
    pass


def private_url(url: str) -> str:
    """``url`` when it is http(s) to a private address (this house, or the tailnet); else ValueError.
    A name is refused too: the container cannot look names up, and a name could point anywhere."""
    parts = urllib.parse.urlsplit(url or "")
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("EMBED_URL must be http://<address>:<port>/v1")
    try:
        ip = ipaddress.ip_address(parts.hostname)
    except ValueError:
        raise ValueError("EMBED_URL must use an IP address, not a name")
    tailnet = ip.version == 4 and ip in ipaddress.ip_network("100.64.0.0/10")
    if not (ip.is_private or tailnet) or ip.is_loopback or ip.is_unspecified:
        raise ValueError("EMBED_URL must be a private address at home: nothing in a vault goes to the internet")
    return url.rstrip("/")


def parse_request(body: bytes) -> Tuple[List[str], str]:
    try:
        data = json.loads(body or b"{}")
    except ValueError:
        raise BadRequest("not JSON")
    texts = data.get("input")
    if isinstance(texts, str):
        texts = [texts]
    if not isinstance(texts, list) or not texts or not all(isinstance(t, str) for t in texts):
        raise BadRequest("input must be a string or a list of strings")
    if len(texts) > MAX_INPUTS:
        raise BadRequest(f"at most {MAX_INPUTS} pieces at once")
    kind = data.get("input_type") or "document"
    if kind not in ("query", "document"):
        raise BadRequest("input_type is query or document")
    return [t[:MAX_CHARS] for t in texts], kind


class Prefixes:
    def __init__(self, query: str = "", document: str = ""):
        self.query, self.document = query, document

    def apply(self, texts: Sequence[str], kind: str) -> List[str]:
        p = self.query if kind == "query" else self.document
        return [p + t for t in texts]


class Local:
    """bge-small on the CPU: CLS pooling, normalised, as the model card says."""

    def __init__(self, model_dir: str, threads: int = 2, idle_s: int = 600):
        self.model_dir, self.threads, self.idle_s = model_dir, threads, idle_s
        self.name = LOCAL_MODEL
        self._session = self._tok = None
        self._lock = threading.Lock()
        self._last = 0.0
        if idle_s > 0:
            threading.Thread(target=self._reap, daemon=True).start()

    def _reap(self) -> None:
        while True:
            time.sleep(30)
            with self._lock:
                if self._session is not None and time.monotonic() - self._last > self.idle_s:
                    self._session = self._tok = None
                    print("model unloaded after a quiet spell", flush=True)

    def _load(self) -> None:
        import onnxruntime
        from tokenizers import Tokenizer
        try:
            onnxruntime.disable_telemetry_events()
        except Exception:
            pass
        opts = onnxruntime.SessionOptions()
        opts.intra_op_num_threads = self.threads
        opts.inter_op_num_threads = 1
        self._session = onnxruntime.InferenceSession(os.path.join(self.model_dir, "model.onnx"), opts,
                                                     providers=["CPUExecutionProvider"])
        tok = Tokenizer.from_file(os.path.join(self.model_dir, "tokenizer.json"))
        tok.enable_truncation(max_length=512)
        tok.enable_padding()
        self._tok = tok

    def __call__(self, texts: Sequence[str]) -> List[List[float]]:
        import numpy as np
        with self._lock:                            # one batch at a time; others wait their turn
            if self._session is None:
                started = time.monotonic()
                self._load()
                print(f"model loaded in {time.monotonic() - started:.1f} s", flush=True)
            enc = self._tok.encode_batch(list(texts))
            feeds = {"input_ids": np.array([e.ids for e in enc], dtype=np.int64),
                     "attention_mask": np.array([e.attention_mask for e in enc], dtype=np.int64)}
            names = {i.name for i in self._session.get_inputs()}
            if "token_type_ids" in names:
                feeds["token_type_ids"] = np.array([e.type_ids for e in enc], dtype=np.int64)
            hidden = self._session.run(None, feeds)[0]
            cls = hidden[:, 0]
            cls = cls / np.clip(np.linalg.norm(cls, axis=1, keepdims=True), 1e-12, None)
            self._last = time.monotonic()
            return cls.astype(float).tolist()


class Upstream:
    """Another machine at home with an OpenAI-style ``/v1/embeddings``."""

    def __init__(self, url: str, model: str, timeout: float = 60.0):
        self.url, self.name, self.timeout = private_url(url), model, timeout

    def __call__(self, texts: Sequence[str]) -> List[List[float]]:
        body = json.dumps({"model": self.name, "input": list(texts)}).encode()
        req = urllib.request.Request(self.url + "/embeddings", data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            out = json.load(r)
        rows = sorted(out["data"], key=lambda d: d.get("index", 0))
        if len(rows) != len(texts):
            raise ValueError("the embedder answered a different number of pieces")
        return [list(map(float, d["embedding"])) for d in rows]


def make_handler(backend: Embed, model: str, prefixes: Prefixes, where: str):
    class Handler(BaseHTTPRequestHandler):
        server_version = "logos-embed"

        def log_message(self, *args) -> None:       # our own log lines only; never the words
            pass

        def _send(self, status: int, body) -> None:
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _error(self, status: int, message: str) -> None:
            self._send(status, {"error": {"message": message}})

        def do_GET(self) -> None:
            if self.path == "/health":
                return self._send(200, {"ok": True, "model": model, "where": where})
            self._error(404, "not found")

        def do_POST(self) -> None:
            if self.path.split("?", 1)[0] != PATH:
                return self._error(404, "not found")
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = 0
            if length <= 0 or length > MAX_BODY:
                return self._error(413 if length > MAX_BODY else 400, "empty or too large")
            try:
                texts, kind = parse_request(self.rfile.read(length))
            except BadRequest as e:
                return self._error(400, str(e))
            started = time.monotonic()
            try:
                vecs = backend(prefixes.apply(texts, kind))
            except Exception as e:
                print(f"could not embed {len(texts)} pieces ({type(e).__name__})", flush=True)
                return self._error(503, "the embedder is not available")
            print(f"{len(texts)} {kind} pieces in {time.monotonic() - started:.2f} s", flush=True)
            self._send(200, {"object": "list", "model": model,
                             "data": [{"object": "embedding", "index": i, "embedding": v} for i, v in enumerate(vecs)]})

    return Handler


def from_env(env=os.environ) -> tuple:
    """(backend, model name, prefixes, where) from the container's environment."""
    url = env.get("EMBED_URL", "").strip()
    if url:
        model = env.get("EMBED_MODEL", "").strip() or LOCAL_MODEL
        backend, where = Upstream(url, model), "another machine at home"
    else:
        backend = Local(env.get("EMBED_MODEL_DIR", "/models/embed"), threads=int(env.get("EMBED_THREADS", "2")),
                        idle_s=int(env.get("EMBED_IDLE_UNLOAD_S", "600")))
        model, where = LOCAL_MODEL, "this machine"
    default_q = BGE_QUERY_PREFIX if model.startswith("bge-") or "/bge-" in model else ""
    prefixes = Prefixes(env.get("EMBED_QUERY_PREFIX", default_q), env.get("EMBED_DOC_PREFIX", ""))
    return backend, model, prefixes, where


def main() -> int:
    backend, model, prefixes, where = from_env()
    port = int(os.environ.get("EMBED_PORT", str(PORT)))
    server = ThreadingHTTPServer(("0.0.0.0", port), make_handler(backend, model, prefixes, where))
    print(f"embedder: listening on {port}, {model} on {where}", flush=True)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
