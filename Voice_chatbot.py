import os
import queue
import re
import tempfile
import threading

import speech_recognition as sr
import sounddevice as sd
import soundfile as sf

from pc_commands import try_handle
import browser_commands
import code_commands
import image_commands
import ollama_chat
import stt_local
import tts_local

# Local model that answers voice queries - no API key, no internet needed.
# llama3.1 (8B, ~4.7GB at Q4) fits comfortably on an 8GB VRAM GPU with room
# to spare. Drop to "llama3.2" (3B) if VRAM is tighter or replies feel slow.
OLLAMA_MODEL = "llama3.2"
SYSTEM_PROMPT = (
    "You are a helpful, friendly voice assistant. Keep replies short and "
    "conversational (1-3 sentences) since they will be read aloud. "
    "Reply in the same language the person used, and ONLY in that language "
    "- never add an English translation, transliteration, or parenthetical "
    "explanation alongside it."
)

# If the default microphone isn't picked up correctly (see the error
# message + device list printed on a mic failure), set this to the correct
# index and restart.
MIC_DEVICE_INDEX = None

# How long each voice-listening attempt waits for speech to start before
# retrying, while racing against typed input. Short retries keep the
# microphone free again quickly once you type instead of speaking.
RACE_VOICE_POLL_SECONDS = 2

# Safety valve: if voice keeps failing for reasons other than normal
# silence (e.g. a persistent transcription error), stop retrying after
# this many attempts in one race rather than looping indefinitely - text
# input is still live in parallel regardless.
MAX_VOICE_RACE_ATTEMPTS = 20

HINDI_SCRIPT_RE = re.compile(r"[\u0900-\u097F]")
TRAILING_PARENS_RE = re.compile(r"\s*\([^()]*\)\s*$")
CONFIRM_WORDS = ("yes", "yeah", "yep", "confirm", "sure", "haan", "ha","yess")
STOP_WORDS = ("stop", "cancel", "shut up")

# Set in main() if a microphone is available. speak() uses these to listen
# for "stop" while it's talking; get_user_input() uses them to race voice
# against typed input. Left as None if no mic is available (text-only).
_recognizer = None
_mic = None

# Only one piece of code should ever have the microphone stream open at a
# time - shared between the input race and the "stop" listener during
# playback, since both can be active close together in time.
_mic_lock = threading.Lock()


def _print_available_microphones():
    print("Available microphones:")
    for i, name in enumerate(sr.Microphone.list_microphone_names()):
        print(f"  {i}: {name}")


def _strip_trailing_translation(text):
    """Belt-and-suspenders for the system prompt instruction above: if a
    reply mixes Hindi script with a trailing parenthetical that contains NO
    Hindi script, that's almost certainly a translation/transliteration the
    model tacked on despite being told not to - drop it. Only ever touches
    replies that contain Hindi script in the first place, so normal English
    replies with parenthetical asides are never affected."""
    if not HINDI_SCRIPT_RE.search(text):
        return text
    match = TRAILING_PARENS_RE.search(text)
    if match and not HINDI_SCRIPT_RE.search(match.group()):
        return text[:match.start()].rstrip()
    return text


def listen(recognizer, mic, timeout=None, quiet=False):
    """Capture one utterance from the microphone and transcribe it locally
    with faster-whisper - no internet involved anywhere in this step.
    Returns None on silence/timeout or if nothing was understood."""
    try:
        with _mic_lock:
            with mic as source:
                recognizer.adjust_for_ambient_noise(source, duration=0.1)
                if not quiet:
                    print("\n🎤 Listening... (speak now)")
                audio = recognizer.listen(source, timeout=timeout)
    except sr.WaitTimeoutError:
        return None
    except (AttributeError, OSError) as e:
        # SpeechRecognition's Microphone can fail to open the audio stream
        # (bad/disconnected device, blocked mic permissions, etc.) and its
        # own cleanup code then raises a confusing masked AttributeError
        # instead of the real cause. Surface something actually useful.
        print(f"\nMicrophone error: {e}")
        _print_available_microphones()
        print("Set MIC_DEVICE_INDEX at the top of Voice_chatbot.py to the correct index and restart.\n")
        return None

    with tempfile.NamedTemporaryFile(delete=False, suffix=".wav") as f:
        temp_path = f.name
        f.write(audio.get_wav_data())

    try:
        text = stt_local.transcribe(temp_path)
    except Exception as e:
        print(f"\nTranscription error: {e}")
        text = None
    finally:
        os.remove(temp_path)

    if not quiet:
        print(f"You said: {text}" if text else "Didn't catch that — try again.")
    return text


def _voice_race_worker(recognizer, mic, q, stop_event):
    """Keeps listening in short bursts until it hears something, or gives
    up once told the race is already over (text won). Never lets an
    exception escape - this runs as a background daemon thread, and an
    unhandled error there would just dump a raw traceback with no way for
    the rest of the assistant to notice or recover."""
    attempts = 0
    while not stop_event.is_set() and attempts < MAX_VOICE_RACE_ATTEMPTS:
        attempts += 1
        try:
            text = listen(recognizer, mic, timeout=RACE_VOICE_POLL_SECONDS, quiet=True)
        except Exception as e:
            print(f"\nVoice input error: {e}")
            return
        if text:
            q.put(("voice", text))
            return


def _text_race_worker(q):
    try:
        typed = input().strip()
    except EOFError:
        typed = ""
    q.put(("text", typed or None))


def get_user_input():
    """Race a microphone listen against typed input - whichever produces
    something first wins this turn. If no microphone is available, this
    just falls back to a plain input() prompt."""
    if _recognizer is None or _mic is None:
        try:
            return input("You: ").strip() or None
        except EOFError:
            return None

    q = queue.Queue()
    stop_event = threading.Event()

    print("\n🎤 Speak now, or type and press Enter:")
    threading.Thread(target=_voice_race_worker, args=(_recognizer, _mic, q, stop_event), daemon=True).start()
    threading.Thread(target=_text_race_worker, args=(q,), daemon=True).start()

    source, text = q.get()
    stop_event.set()  # tell an unfinished voice attempt to stop retrying
    if source == "voice" and text:
        print(f"You said: {text}")
    return text


def _wait_or_interrupt():
    """Block until playback finishes. If a microphone is active, poll it
    in short bursts while playing and cut the reply short if the word
    "stop" is heard."""
    if _recognizer is None or _mic is None:
        sd.wait()
        return

    while True:
        try:
            if not sd.get_stream().active:
                break
        except Exception:
            break  # nothing playing (already finished / never started)

        try:
            with _mic_lock:
                with _mic as source:
                    audio = _recognizer.listen(source, timeout=2, phrase_time_limit=2)
        except sr.WaitTimeoutError:
            continue  # no speech in this window - keep polling
        except Exception:
            break  # mic trouble mid-playback - just let the reply finish

        with tempfile.NamedTemporaryFile(delete=False, suffix=".wav") as f:
            chunk_path = f.name
            f.write(audio.get_wav_data())
        try:
            heard = stt_local.transcribe(chunk_path)
        finally:
            os.remove(chunk_path)

        if heard and any(word in heard.lower() for word in STOP_WORDS):
            sd.stop()
            print("(stopped)")
            break


def speak(text):
    """Convert text to speech with Piper (fully offline) and play it.
    Saying "stop" while it's talking cuts the reply short."""
    print(f"Assistant: {text}")
    voice_path = tts_local.VOICE_HI_PATH if HINDI_SCRIPT_RE.search(text) else tts_local.VOICE_EN_PATH

    with tempfile.NamedTemporaryFile(delete=False, suffix=".wav") as f:
        temp_path = f.name

    try:
        tts_local.synthesize_to_file(text, voice_path, temp_path)
        data, samplerate = sf.read(temp_path, dtype="float32")
        sd.play(data, samplerate)
        _wait_or_interrupt()
    except Exception as e:
        print(f"TTS playback error: {e}")
    finally:
        os.remove(temp_path)


def main():
    global _recognizer, _mic

    try:
        _recognizer = sr.Recognizer()
        _mic = sr.Microphone(device_index=MIC_DEVICE_INDEX)
        print("Voice chatbot ready - speak or type, whichever's faster. Say/type 'quit', 'exit', or 'stop' to end.")
    except Exception as e:
        _recognizer, _mic = None, None
        print(f"Microphone unavailable ({e}) - falling back to text-only input.")
        print("Voice chatbot ready (text only). Type 'quit', 'exit', or 'stop' to end.")

    chat = ollama_chat.OllamaChat(model=OLLAMA_MODEL, system_prompt=SYSTEM_PROMPT)

    def confirm():
        """Used by pc_commands for yes/no confirmations (e.g. before deleting)."""
        reply = get_user_input()
        return reply is not None and reply.strip().lower() in CONFIRM_WORDS

    try:
        while True:
            user_text = get_user_input()
            if user_text is None:
                continue

            if user_text.strip().lower() in ("quit", "exit", "stop","bye-bye","bye"):
                speak("Goodbye!")
                break

            if browser_commands.try_handle(user_text, speak):
                continue

            if try_handle(user_text, speak, confirm):
                continue

            if code_commands.is_code_request(user_text):
                code_commands.generate_and_save(user_text, speak)
                continue

            if image_commands.is_image_request(user_text):
                image_commands.generate_and_save_image(user_text, speak)
                continue

            try:
                reply = chat.send_message(user_text)
            except Exception as e:
                print(f"Ollama error: {e}")
                speak("Sorry, I couldn't reach the local Ollama model. Make sure Ollama is running.")
                continue

            speak(_strip_trailing_translation(reply))
    finally:
        browser_commands.shutdown()


if __name__ == "__main__":
    main()