"""
code_commands.py - Voice-triggered code generation: "write code to ..." /
"generate a python script that ..." / "create code for ..." etc.

Runs entirely on the local Ollama model - no API key, no internet needed.

Code quality depends on the model: general chat models like llama3.1 handle
simple scripts fine. For anything more involved, pull a coding-focused
model (`ollama pull qwen2.5-coder`) and set CODE_GEN_MODEL below to it.
"""

import json
import os
import re
import time

import ollama

CODE_TRIGGER_RE = re.compile(
    r"^(?:generate|write|create)(?: a| an| some)? (?:code|script|program|function|class)\b",
    re.IGNORECASE,
)

CODE_DIR = os.path.join(os.path.expanduser("~"), "Desktop", "VoiceAssistant", "code")
os.makedirs(CODE_DIR, exist_ok=True)

# Reuses the main chat model by default. Swap for a coding-focused model
# (after pulling it) for noticeably better results on non-trivial requests.
CODE_GEN_MODEL = "llama3.2"

SYSTEM_PROMPT = (
    "You generate code files from a short spoken request. Reply with ONLY a "
    "single JSON object — no markdown fences, no explanation — in exactly "
    "this shape: {\"filename\": \"short_snake_case_name.ext\", \"code\": \"...\"}. "
    "Choose a sensible filename and extension for whatever language the "
    "request implies (default to Python/.py if it's not specified). The "
    "code field must be the complete, working code as plain text, with real "
    "newline characters, and no markdown formatting inside it."
)

LANGUAGE_EXTENSIONS = {
    "python": ".py", "javascript": ".js", "typescript": ".ts", "java": ".java",
    "c++": ".cpp", "c#": ".cs", "html": ".html", "css": ".css",
    "bash": ".sh", "shell": ".sh", "sql": ".sql", "go": ".go",
    "rust": ".rs", "ruby": ".rb", "php": ".php",
}


def is_code_request(text):
    return bool(CODE_TRIGGER_RE.match(text.strip()))


def _guess_extension(text):
    t = text.lower()
    for lang, ext in LANGUAGE_EXTENSIONS.items():
        if lang in t:
            return ext
    return ".py"


def _strip_fences(raw):
    return re.sub(r"^```[a-zA-Z]*\n?|```$", "", raw.strip(), flags=re.MULTILINE).strip()


def _unique_path(filename):
    """Avoid silently overwriting a previous generated file with the same name."""
    base, ext = os.path.splitext(filename)
    candidate = filename
    n = 1
    while os.path.exists(os.path.join(CODE_DIR, candidate)):
        candidate = f"{base}_{n}{ext}"
        n += 1
    return os.path.join(CODE_DIR, candidate)


def generate_and_save(request_text, speak, model=CODE_GEN_MODEL):
    """Ask the local Ollama model for code based on `request_text` and save
    it to CODE_DIR."""
    speak("Generating the code, one moment.")

    try:
        response = ollama.chat(
            model=model,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": request_text},
            ],
        )
        raw = response["message"]["content"]
    except Exception as e:
        speak("Sorry, I couldn't reach the local Ollama model for that.")
        print(f"Code generation error: {e}")
        return

    cleaned = _strip_fences(raw)
    try:
        data = json.loads(cleaned)
        filename = os.path.basename(data["filename"].strip())
        code = data["code"]
    except Exception:
        # Fallback: the model didn't return valid JSON (more common with
        # smaller local models) - treat the whole reply as code and guess
        # a filename/extension instead.
        code = cleaned
        filename = f"generated_{int(time.time())}{_guess_extension(request_text)}"

    if not filename or filename in (".", ".."):
        filename = f"generated_{int(time.time())}.py"

    path = _unique_path(filename)
    with open(path, "w", encoding="utf-8") as f:
        f.write(code)

    print(f"\n📝 Code saved: {path}\n{'-' * 40}\n{code}\n{'-' * 40}")
    speak(f"Saved the code to {os.path.basename(path)}.")
