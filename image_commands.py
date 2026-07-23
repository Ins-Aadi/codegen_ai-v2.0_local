import os
import re
import time
from urllib.parse import quote

import requests

IMAGE_DIR = os.path.join(os.path.expanduser("~"), "Desktop", "VoiceAssistant", "images")
os.makedirs(IMAGE_DIR, exist_ok=True)

# Pollinations' classic image endpoint - free, no signup, no API key required.
# The 'flux' and 'turbo' models are unmetered; anonymous requests are
# rate-limited to roughly one every 15 seconds. If POLLINATIONS_API_KEY is
# set (free to get at https://enter.pollinations.ai, no payment required),
# it's used to raise the rate limit and reliably drop the watermark - but
# it's entirely optional, everything below works without one.
POLLINATIONS_URL = "https://image.pollinations.ai/prompt/{prompt}"
IMAGE_MODEL = "flux"
IMAGE_WIDTH = 1024
IMAGE_HEIGHT = 1024
REQUEST_TIMEOUT = 90  # first request to an idle model can be slow to "cold start"

# "generate/create/make [me] [a/an/some] image/picture/... [of/showing/depicting] <subject>"
NOUN_IMAGE_RE = re.compile(
    r"^(?:generate|create|make)(?: me)?(?: a| an| some)? "
    r"(?:image|picture|photo|drawing|illustration|painting|artwork)\b"
    r"(?:\s+(?:of|showing|depicting))?\s*(?P<prompt>.*)$",
    re.IGNORECASE,
)

# "draw/paint/sketch/illustrate [me] [a/an/some] <subject>" - no noun needed,
# the verb itself already implies an image.
VERB_IMAGE_RE = re.compile(
    r"^(?:draw|paint|sketch|illustrate)(?: me)?(?: a| an| some)?\s+(?P<prompt>.+)$",
    re.IGNORECASE,
)


def _match(text):
    t = text.strip()
    return NOUN_IMAGE_RE.match(t) or VERB_IMAGE_RE.match(t)


def is_image_request(text):
    return _match(text) is not None


def _slugify(text, max_words=6):
    words = re.findall(r"[a-zA-Z0-9]+", text.lower())[:max_words]
    return "_".join(words) or "generated_image"


def _unique_path(filename):
    """Avoid silently overwriting a previous generated image with the same name."""
    base, ext = os.path.splitext(filename)
    candidate = filename
    n = 1
    while os.path.exists(os.path.join(IMAGE_DIR, candidate)):
        candidate = f"{base}_{n}{ext}"
        n += 1
    return os.path.join(IMAGE_DIR, candidate)


def generate_and_save_image(request_text, speak):
    """Ask Pollinations (free, no key needed) for an image based on
    `request_text` and save it to IMAGE_DIR."""
    match = _match(request_text)
    prompt = (match.group("prompt").strip() if match else "") or request_text.strip()

    speak("Generating the image, one moment.")

    url = POLLINATIONS_URL.format(prompt=quote(prompt))
    params = {
        "model": IMAGE_MODEL,
        "width": IMAGE_WIDTH,
        "height": IMAGE_HEIGHT,
        "nologo": "true",
        "seed": int(time.time()),  # vary the seed so repeat prompts don't return a cached image
    }
    api_key = os.environ.get("POLLINATIONS_API_KEY")
    if api_key:
        params["key"] = api_key

    try:
        response = requests.get(url, params=params, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
    except requests.exceptions.RequestException as e:
        speak("Sorry, I couldn't reach Pollinations for that image.")
        print(f"Image generation error: {e}")
        return

    content_type = response.headers.get("Content-Type", "")
    if "image" not in content_type:
        speak("Sorry, that image couldn't be generated.")
        print(f"Unexpected response ({content_type}): {response.text[:300]}")
        return

    ext = ".jpg" if "jpeg" in content_type else ".png"
    filename = f"{_slugify(prompt)}{ext}"
    path = _unique_path(filename)
    with open(path, "wb") as f:
        f.write(response.content)

    print(f"\n🖼️  Image saved: {path}\n")
    speak(f"Saved the image as {os.path.basename(path)}.")
