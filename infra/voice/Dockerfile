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
#                                       (gateway/voice_host.py passes WORDS_FROM=logos-stt:3), else
#                                       fetched from Hugging Face at a fixed revision, each file
#                                       checked against its own SHA-256
# The running container never downloads anything (HF_HUB_OFFLINE).

ARG WORDS_FROM=words-fetched

FROM python@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b AS base

FROM base AS words-fetched
ARG WORDS_MODEL=https://huggingface.co/csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8/resolve/47ae16ffe8296c615b38407145d645adf5f9e8c0
ARG ENCODER_SHA256=269c3819b33395c9a85b68afa6378d76cb52ccb2f38cb9e657285c23e0a1ebe8
ARG DECODER_SHA256=0222a86147299d4dee90edf95b6d13827edb42ad8b7c9cf0b2582f030937c0b5
ARG JOINER_SHA256=cbd02f3696e9944970111fb439d9c3fd365a80374565f13f2b9c7007d253fc98
ARG TOKENS_SHA256=d58544679ea4bc6ac563d1f545eb7d474bd6cfa467f0a6e2c1dc1c7d37e3c35d
COPY fetch.py /build/fetch.py
RUN python /build/fetch.py fetch "${WORDS_MODEL}/encoder.int8.onnx" "${ENCODER_SHA256}" /models/words/encoder.int8.onnx \
 && python /build/fetch.py fetch "${WORDS_MODEL}/decoder.int8.onnx" "${DECODER_SHA256}" /models/words/decoder.int8.onnx \
 && python /build/fetch.py fetch "${WORDS_MODEL}/joiner.int8.onnx" "${JOINER_SHA256}" /models/words/joiner.int8.onnx \
 && python /build/fetch.py fetch "${WORDS_MODEL}/tokens.txt" "${TOKENS_SHA256}" /models/words/tokens.txt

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
