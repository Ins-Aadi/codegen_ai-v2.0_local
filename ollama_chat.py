"""
ollama_chat.py - Local LLM chat via Ollama. No API key, no internet, no
cloud calls - everything runs on your own machine.

SETUP
    1. Install Ollama:  https://ollama.com
    2. Pull a model:    ollama pull llama3.1
       (8B, ~4.7GB at Q4 - comfortable on an 8GB VRAM GPU with room to
       spare. Swap DEFAULT_MODEL below if you pull a different one - e.g.
       llama3.2 (3B) is lighter/faster if VRAM is tighter than 8GB.)
    3. pip install ollama   (already in requirements.txt)

    Ollama runs its own local server on http://localhost:11434, usually
    starting automatically after install. If replies fail with a connection
    error, run `ollama serve` in a separate terminal first.
"""

import ollama

DEFAULT_MODEL = "llama3.1"
DEFAULT_SYSTEM_PROMPT = (
    "You are a helpful, friendly voice assistant. Keep replies short and "
    "conversational (1-3 sentences) since they will be read aloud."
)


class OllamaChat:
    """Keeps conversation history across turns. send_message() returns the
    reply text directly."""

    def __init__(self, model=DEFAULT_MODEL, system_prompt=DEFAULT_SYSTEM_PROMPT):
        self.model = model
        self.messages = [{"role": "system", "content": system_prompt}]

    def send_message(self, text):
        self.messages.append({"role": "user", "content": text})
        response = ollama.chat(model=self.model, messages=self.messages)
        reply = response["message"]["content"]
        self.messages.append({"role": "assistant", "content": reply})
        return reply
