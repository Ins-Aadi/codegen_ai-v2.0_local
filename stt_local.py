"""
stt_local.py - Fully offline speech-to-text using faster-whisper (a local
Whisper model). No internet, no API key - runs entirely on your own
GPU/CPU. Mic capture was already local (speech_recognition's Microphone) -
this only replaces the old cloud transcription step (recognize_google).

SETUP
    pip install faster-whisper   (already in requirements.txt)
    First run downloads the model once from Hugging Face (needs internet
    that one time); it's cached locally afterward and fully offline from
    then on.
"""

import threading

from faster_whisper import WhisperModel

# "small" balances speed and accuracy well for short voice commands.
# Drop to "base" for more speed, or up to "medium" for more accuracy - your
# 8GB VRAM has room for either alongside the Ollama model.
MODEL_SIZE = "small"

_model = None
_device = "auto"
# Simultaneous voice+text mode can call transcribe() from more than one
# thread at once (input racing + the "stop" listener during playback).
# One model instance isn't safe for concurrent GPU inference, so serialize.
_lock = threading.Lock()


def _get_model():
    global _model
    if _model is None:
        # device="auto" picks your GPU if CUDA is visible, CPU otherwise.
        # This only checks that a GPU exists, not that the CUDA/cuBLAS
        # runtime libraries are actually loadable - that failure only shows
        # up later, at first real inference (see the fallback in
        # transcribe() below).
        _model = WhisperModel(MODEL_SIZE, device=_device)
    return _model


def _fall_back_to_cpu():
    global _model, _device
    _device = "cpu"
    _model = WhisperModel(MODEL_SIZE, device="cpu")


def transcribe(wav_path):
    """Transcribe a WAV file and return the recognized text, or None if
    nothing was understood. Auto-detects the spoken language per utterance,
    so English and Hindi both work without any extra configuration."""
    model = _get_model()
    with _lock:
        try:
            segments, _ = model.transcribe(wav_path)
            text = "".join(segment.text for segment in segments).strip()
        except RuntimeError:
            if _device == "cpu":
                raise  # already on CPU - this isn't a GPU/driver problem
            _fall_back_to_cpu()
            segments, _ = _model.transcribe(wav_path)
            text = "".join(segment.text for segment in segments).strip()
    return text or None