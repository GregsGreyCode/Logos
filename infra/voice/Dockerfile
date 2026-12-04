# Logos voice service: speech-to-text for every agent, in one place (F31).
#
# One container serves every agent, so the server pays for the model once instead of once per agent,
# and the agent image stays upstream. Agents send a voice note here and get text back
# (gateway/voice.py, mounted read-only at start; gateway/voice_host.py runs it).
#
# Since 4 Dec the words come from NVIDIA Parakeet TDT 0.6B v3 (the house speaker's model, logos-stt),
# and Whisper small stays in the image as the fallback (VOICE_ENGINE=whisper, or when Parakeet will
# not load).
#
# Third-party parts:
#   faster-whisper 1.2.1 and av 18.1.0  the same pins hermes-agent v0.23.1 uses for its own speech-to-
#                                       text extra (approved 2026-11-16). PyAV reads any recording;
#                                       faster-whisper's Silero VAD (bundled with it) finds the pauses
#                                       a long recording is cut at
#   Systran/faster-whisper-small        multilingual Whisper "small", fetched at build time at a fixed
#                                       revision: the fallback
#   sherpa-onnx 2.0.1                   runs Parakeet (Apache-2.0), the speaker's pin
#   NVIDIA Parakeet TDT 0.6B v3, int8   English, French and 23 other European languages (CC-BY-4.0),
#                                       as packaged by sherpa-onnx. The same files as logos-stt:
#                                       copied from that image when it is on the machine
#                                       (gateway/voice_host.py passes WORDS_FROM=logos-stt:2), else
#                                       fetched and checked against the same SHA-256
# The running container never downloads anything (HF_HUB_OFFLINE).

ARG WORDS_FROM=words-fetched

FROM python@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b AS base

FROM base AS words-fetched
ARG WORDS_MODEL=https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8.tar.bz2
ARG WORDS_MODEL_SHA256=1495e91b59d7fc53ddca91f3431758ec99f8fa253fdb0e1e851be0f72b14b0f9
RUN python -c "import hashlib, os, sys, tarfile, urllib.request; \
url, want, tmp = sys.argv[1], sys.argv[2], '/tmp/words.tar.bz2'; \
urllib.request.urlretrieve(url, tmp); \
got = hashlib.sha256(open(tmp, 'rb').read()).hexdigest(); \
got == want or sys.exit(f'checksum {got} is not the pinned {want}'); \
os.makedirs('/models/words'); tar = tarfile.open(tmp); \
[open('/models/words/' + m.name.split('/')[-1], 'wb').write(tar.extractfile(m).read()) \
 for m in tar.getmembers() if m.isfile() and m.name.count('/') == 1]; \
os.remove(tmp)" "${WORDS_MODEL}" "${WORDS_MODEL_SHA256}"

FROM ${WORDS_FROM} AS words

FROM base
RUN pip install --no-cache-dir faster-whisper==1.2.1 av==18.1.0 ctranslate2==4.9.0 onnxruntime==1.32.0 \
    sherpa-onnx==2.0.1 sherpa-onnx-core==2.0.1

ARG MODEL_REPO=Systran/faster-whisper-small
ARG MODEL_REVISION=536b0662742c02347bc0e980a01041f333bce120
RUN python -c "from huggingface_hub import snapshot_download; \
snapshot_download('${MODEL_REPO}', revision='${MODEL_REVISION}', local_dir='/models/whisper')" \
 && rm -rf /models/whisper/.cache /root/.cache

COPY --from=words /models/words/encoder.int8.onnx /models/words/decoder.int8.onnx \
     /models/words/joiner.int8.onnx /models/words/tokens.txt /models/parakeet/
RUN chmod -R a+rX /models

ENV HF_HUB_OFFLINE=1 \
    VOICE_MODEL=/models/whisper \
    VOICE_PARAKEET=/models/parakeet \
    VOICE_ENGINE=parakeet \
    PYTHONUNBUFFERED=1

LABEL org.opencontainers.image.title="logos-voice" \
      org.opencontainers.image.description="Speech-to-text for Logos agents (Parakeet TDT 0.6B v3 via sherpa-onnx; faster-whisper Whisper small as the fallback)" \
      org.opencontainers.image.source="https://github.com/GregsGreyCode/Logos"

USER 10000:10000
