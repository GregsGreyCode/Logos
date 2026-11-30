# Logos embedder: text to vectors for the vault's search by meaning (F47 phase 2).
#
# Agents send pieces of their file notes and their search words here and get vectors back
# (gateway/embed.py, mounted read-only at start; gateway/embed_host.py runs it). It holds no
# tokens and keeps nothing. With EMBED_URL set it passes requests on to another machine at home
# instead (the future AI PC), and the model below stays unloaded.
#
# Third-party parts:
#   onnxruntime 1.32.0       runs the model on the CPU (the same pin as the voice service)
#   tokenizers 0.23.3        the model's own tokenizer (Apache-2.0)
#   numpy 2.5.4              arrays for the above (BSD)
#   BAAI/bge-small-en-v1.5   33M parameters, 384 dimensions, MIT licence; its ONNX export and
#                            tokenizer, fetched at build time at a fixed revision (about 135 MB)
# The running container never downloads anything.

FROM python@sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b

RUN pip install --no-cache-dir onnxruntime==1.32.0 tokenizers==0.23.3 numpy==2.5.4

ARG MODEL_REPO=BAAI/bge-small-en-v1.5
ARG MODEL_REVISION=5c38ec7c405ec4b44b94cc5a9bb96e735b38267a
RUN mkdir -p /models/embed && cd /models/embed && for f in onnx/model.onnx tokenizer.json; do \
      python -c "import sys, urllib.request; urllib.request.urlretrieve(sys.argv[1], sys.argv[2])" \
        "https://huggingface.co/${MODEL_REPO}/resolve/${MODEL_REVISION}/${f}" "$(basename ${f})" || exit 1; \
    done && chmod -R a+rX /models && rm -rf /root/.cache

ENV EMBED_MODEL_DIR=/models/embed \
    PYTHONUNBUFFERED=1

LABEL org.opencontainers.image.title="logos-embed" \
      org.opencontainers.image.description="Text embeddings for Logos vault search (bge-small on the CPU)" \
      org.opencontainers.image.source="https://github.com/GregsGreyCode/Logos"

USER 10000:10000
