"""
tts_local.py - Fully offline text-to-speech using Piper. No internet, no
API key, no cloud calls - runs entirely on your own machine.

SETUP
    pip install piper-tts   (already in requirements.txt)
    Download voices once, into a "voices" folder next to this script (needs
    internet that one time; fully offline after):
        python -m piper.download_voices --data-dir voices en_US-lessac-medium
        python -m piper.download_voices --data-dir voices hi_IN-priyamvada-medium
    Browse other voices/languages at https://rhasspy.github.io/piper-samples/
"""

import os
import wave

from piper import PiperVoice

_VOICE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "voices")
VOICE_EN_PATH = os.path.join(_VOICE_DIR, "en_US-lessac-medium.onnx")
VOICE_HI_PATH = os.path.join(_VOICE_DIR, "hi_IN-priyamvada-medium.onnx")

_voices = {}


def _get_voice(path):
    if path not in _voices:
        json_path = path + ".json"
        if not os.path.exists(path) or not os.path.exists(json_path):
            voice_name = os.path.splitext(os.path.basename(path))[0]
            raise FileNotFoundError(
                f"Piper voice '{voice_name}' not found in {_VOICE_DIR}. "
                f"Download it with: python -m piper.download_voices --data-dir voices {voice_name}"
            )
        _voices[path] = PiperVoice.load(path)
    return _voices[path]


def synthesize_to_file(text, voice_path, out_path):
    """Render `text` to a WAV file at `out_path` using the voice at `voice_path`."""
    voice = _get_voice(voice_path)
    with wave.open(out_path, "wb") as wav_file:
        voice.synthesize_wav(text, wav_file)
