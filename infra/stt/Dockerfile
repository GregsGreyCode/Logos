# Logos speech-to-text for the house speaker, and who said it (Voice VO.1).
#
# Home Assistant sends what the speaker heard over the Wyoming protocol and gets the words back
# (gateway/stt.py, mounted read-only at start with gateway/voiceprint.py; gateway/stt_host.py runs
# it). From the same audio it makes a voice embedding the dashboard compares with the voice prints
# it holds. It holds no voice prints and no agent tokens, and no audio beyond two minutes in memory while someone
# has opted in to "Help the speaker learn my voice" (gateway/voice_learn.py).
#
# Third-party parts:
#   sherpa-onnx 2.0.1                  runs both models (Apache-2.0; it carries its own onnxruntime)
#   NVIDIA Parakeet TDT 0.6B v3, int8  speech to text in English, French and 23 other European languages
#                                      (CC-BY-4.0), as packaged by sherpa-onnx: v2 (English only, the model
#                                      Home Assistant's Whisper add-on picks by default) with French added
#                                      (V3.4). Fetched from Hugging Face at a fixed
#                                      revision, each file pinned by its own SHA-256.
#   3D-Speaker CAM++ (zh_en common advanced), from sherpa-onnx's model releases, pinned by SHA-256
#                                      (the model the wake-word spike used)
#   av 18.1.0, numpy 2.3.4             reading browser recordings (the voice service's av pin)
#   wyoming 1.11.0                     the protocol Home Assistant speaks to voice services (MIT)
#   LibriSpeech dev-clean (openslr.org, CC BY 4.0), pinned by SHA-256: three short clips of each of
#                                      its 40 speakers are kept as the reference voices
# Everything is fetched at build time; the running container never downloads anything.

FROM python@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b AS base
RUN pip install --no-cache-dir sherpa-onnx==2.0.1 sherpa-onnx-core==2.0.1 av==18.1.0 numpy==2.3.4 wyoming==1.11.0

FROM base AS cohort
COPY fetch.py /build/fetch.py
ARG LIBRISPEECH=https://www.openslr.org/resources/12/dev-clean.tar.gz
ARG LIBRISPEECH_SHA256=76f87d090650617fca0cac8f88b9416e0ebf80350acb97b343a85fa903728ab3
RUN python /build/fetch.py fetch "${LIBRISPEECH}" "${LIBRISPEECH_SHA256}" /build/dev-clean.tar.gz \
 && python /build/fetch.py cohort /build/dev-clean.tar.gz /cohort \
 && rm /build/dev-clean.tar.gz

FROM base AS models
COPY fetch.py /build/fetch.py
ARG WORDS_MODEL=https://huggingface.co/csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8/resolve/47ae16ffe8296c615b38407145d645adf5f9e8c0
ARG ENCODER_SHA256=269c3819b33395c9a85b68afa6378d76cb52ccb2f38cb9e657285c23e0a1ebe8
ARG DECODER_SHA256=0222a86147299d4dee90edf95b6d13827edb42ad8b7c9cf0b2582f030937c0b5
ARG JOINER_SHA256=cbd02f3696e9944970111fb439d9c3fd365a80374565f13f2b9c7007d253fc98
ARG TOKENS_SHA256=d58544679ea4bc6ac563d1f545eb7d474bd6cfa467f0a6e2c1dc1c7d37e3c35d
ARG SPEAKER_MODEL=https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx
ARG SPEAKER_MODEL_SHA256=53cab20ba8f2eb2f6e2d89ecc18e88ef3222169b61b4419cbc13666744a4574b
RUN python /build/fetch.py fetch "${WORDS_MODEL}/encoder.int8.onnx" "${ENCODER_SHA256}" /models/words/encoder.int8.onnx \
 && python /build/fetch.py fetch "${WORDS_MODEL}/decoder.int8.onnx" "${DECODER_SHA256}" /models/words/decoder.int8.onnx \
 && python /build/fetch.py fetch "${WORDS_MODEL}/joiner.int8.onnx" "${JOINER_SHA256}" /models/words/joiner.int8.onnx \
 && python /build/fetch.py fetch "${WORDS_MODEL}/tokens.txt" "${TOKENS_SHA256}" /models/words/tokens.txt \
 && python /build/fetch.py fetch "${SPEAKER_MODEL}" "${SPEAKER_MODEL_SHA256}" /models/campplus.onnx

FROM base
COPY --from=models /models /models
COPY --from=cohort /cohort /models/cohort
RUN chmod -R a+rX /models

ENV STT_WORDS=/models/words \
    STT_SPEAKER=/models/campplus.onnx \
    STT_COHORT=/models/cohort \
    PYTHONUNBUFFERED=1

LABEL org.opencontainers.image.title="logos-stt" \
      org.opencontainers.image.description="Speech to text for the Logos house speaker, and who said it (Parakeet v3, CAM++, Wyoming)" \
      org.opencontainers.image.source="https://github.com/GregsGreyCode/Logos"

USER 10000:10000
