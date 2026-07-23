"""
browser_commands.py - Voice-controlled browser automation via Selenium.

Recognized phrases (case-insensitive):
    "open browser" / "launch the browser"          starts a visible Chrome session
    "close browser" / "quit the browser"            ends it
    "go to <site>" / "navigate to <site>"           loads a URL (or searches Google
                                                      if it doesn't look like a URL)
    "search google for <query>"                      also: youtube, amazon, wikipedia, bing
    "search for <query>" / "google <query>"          defaults to Google
    "click <text>" / "click on the <text> button"    finds and clicks a link/button by its text
    "type <text>" / "type <text> in the <field>"     types into a field (or the focused element)
    "press enter"
    "scroll up" / "scroll down" / "scroll to top" / "scroll to bottom"
    "read the page" / "read this page to me"         speaks a short excerpt of the page text
    "go back" / "go forward" / "refresh the page"

SAFETY / RELIABILITY NOTES
    - Requires Chrome installed. Selenium 4.6+ ships "Selenium Manager", which
      auto-downloads the matching chromedriver - no manual driver setup needed.
    - The browser window is visible (not headless) since the whole point is to
      watch it act on your commands.
    - Only one browser session runs at a time, shared across commands.
    - "open <app>" / "close <app>" (without the word "browser") still go to
      pc_commands as before - this module only claims phrases that explicitly
      say "browser", "go to", "search", "click", "type", "scroll", or "read".
"""

import re
import time
from urllib.parse import quote

from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import WebDriverException, TimeoutException

WAIT_SECONDS = 10
READ_PAGE_CHAR_LIMIT = 500

LAUNCH_RE = re.compile(r"^(?:open|launch|start)(?: the| a| an)? (?:automated |web )?browser$", re.IGNORECASE)
QUIT_RE = re.compile(r"^(?:close|quit|stop|shut(?: down)?)(?: the)? browser$", re.IGNORECASE)
NAVIGATE_RE = re.compile(r"^(?:go to|navigate to|browse to)(?: the| a)? (?:website |site |page )?(?P<target>.+)$", re.IGNORECASE)
SEARCH_SITE_RE = re.compile(r"^search (?P<site>google|youtube|amazon|wikipedia|bing) for (?P<query>.+)$", re.IGNORECASE)
SEARCH_DEFAULT_RE = re.compile(r"^(?:search for|google) (?P<query>.+)$", re.IGNORECASE)
CLICK_RE = re.compile(r"^click(?: on)?(?: the)? (?P<target>.+?)(?:\s+(?:button|link))?$", re.IGNORECASE)
SCROLL_RE = re.compile(r"^scroll (?:to (?:the )?)?(?P<direction>up|down|top|bottom)$", re.IGNORECASE)
TYPE_RE = re.compile(r"^type (?P<text>.+?)(?:\s+(?:in|into)(?: the)? (?P<field>.+))?$", re.IGNORECASE)
PRESS_ENTER_RE = re.compile(r"^press enter$", re.IGNORECASE)
READ_PAGE_RE = re.compile(r"^read (?:the |this )?page(?: to me)?$", re.IGNORECASE)
BACK_RE = re.compile(r"^go back$", re.IGNORECASE)
FORWARD_RE = re.compile(r"^go forward$", re.IGNORECASE)
REFRESH_RE = re.compile(r"^(?:refresh|reload)(?: the page)?$", re.IGNORECASE)

SEARCH_URL_TEMPLATES = {
    "google": "https://www.google.com/search?q={q}",
    "youtube": "https://www.youtube.com/results?search_query={q}",
    "amazon": "https://www.amazon.com/s?k={q}",
    "wikipedia": "https://en.wikipedia.org/w/index.php?search={q}",
    "bing": "https://www.bing.com/search?q={q}",
}

_driver = None  # module-level singleton - one browser session shared across commands


def _xpath_literal(s):
    """Safely quote a string for embedding in an XPath expression, even if
    it contains single or double quotes."""
    if "'" not in s:
        return f"'{s}'"
    if '"' not in s:
        return f'"{s}"'
    parts = s.split("'")
    return "concat('" + "', \"'\", '".join(parts) + "')"


def _resolve_url(text):
    t = text.strip()
    if re.match(r"^https?://", t, re.IGNORECASE):
        return t
    if " " not in t and "." in t:
        return f"https://{t}"
    if " " not in t:
        return f"https://{t}.com"
    return SEARCH_URL_TEMPLATES["google"].format(q=quote(t))


def _lower_translate(attr):
    return f"translate({attr}, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz')"


def _wait_for_clickable(target):
    literal = _xpath_literal(target.lower())
    xpath = (
        "//*[self::a or self::button or self::input or @role='button']"
        f"[contains({_lower_translate('normalize-space(string(.))')}, {literal})"
        f" or contains({_lower_translate('@value')}, {literal})"
        f" or contains({_lower_translate('@aria-label')}, {literal})]"
    )
    return WebDriverWait(_driver, WAIT_SECONDS).until(EC.element_to_be_clickable((By.XPATH, xpath)))


def _wait_for_input(field_hint):
    literal = _xpath_literal(field_hint.lower())
    xpath = (
        "//*[self::input or self::textarea]"
        f"[contains({_lower_translate('@placeholder')}, {literal})"
        f" or contains({_lower_translate('@aria-label')}, {literal})"
        f" or contains({_lower_translate('@name')}, {literal})]"
    )
    return WebDriverWait(_driver, WAIT_SECONDS).until(EC.presence_of_element_located((By.XPATH, xpath)))


def _require_driver(speak):
    if _driver is None:
        speak("The browser isn't open yet. Say 'open browser' first.")
        return False
    return True


def _handle_launch(speak):
    global _driver
    if _driver is not None:
        speak("The browser is already open.")
        return
    try:
        _driver = webdriver.Chrome()
        _driver.get("https://www.google.com")
        speak("Browser opened.")
    except WebDriverException as e:
        _driver = None
        speak("I couldn't open the browser. Make sure Chrome is installed.")
        print(f"Browser launch error: {e}")


def _handle_quit(speak):
    global _driver
    if _driver is None:
        speak("The browser isn't open.")
        return
    try:
        _driver.quit()
    except WebDriverException:
        pass
    _driver = None
    speak("Browser closed.")


def _handle_navigate(target, speak):
    url = _resolve_url(target)
    try:
        _driver.get(url)
        time.sleep(1)  # brief settle time for the page to start rendering
        speak(f"Loaded {target}.")
    except WebDriverException as e:
        speak(f"I couldn't load {target}.")
        print(f"Navigation error: {e}")


def _handle_search(query, site, speak):
    url = SEARCH_URL_TEMPLATES[site].format(q=quote(query))
    try:
        _driver.get(url)
        time.sleep(1)
        speak(f"Searched {site} for {query}.")
    except WebDriverException as e:
        speak(f"I couldn't search {site} for that.")
        print(f"Search error: {e}")


def _handle_click(target, speak):
    try:
        element = _wait_for_clickable(target)
        element.click()
        speak(f"Clicked {target}.")
    except TimeoutException:
        speak(f"I couldn't find anything called {target} on this page.")
    except WebDriverException as e:
        speak(f"I found {target} but couldn't click it.")
        print(f"Click error: {e}")


def _handle_type(text, field, speak):
    try:
        if field:
            element = _wait_for_input(field)
        else:
            element = _driver.switch_to.active_element
        element.clear()
    except Exception:
        pass  # some fields (e.g. contenteditable) don't support clear() - fine to skip
    try:
        if field:
            element = _wait_for_input(field)
        else:
            element = _driver.switch_to.active_element
        element.send_keys(text)
        speak(f"Typed {text}.")
    except TimeoutException:
        speak(f"I couldn't find a field called {field} on this page.")
    except WebDriverException as e:
        speak("I couldn't type that.")
        print(f"Type error: {e}")


def _handle_scroll(direction, speak):
    scripts = {
        "up": "window.scrollBy(0, -600);",
        "down": "window.scrollBy(0, 600);",
        "top": "window.scrollTo(0, 0);",
        "bottom": "window.scrollTo(0, document.body.scrollHeight);",
    }
    _driver.execute_script(scripts[direction])
    speak(f"Scrolled {direction}.")


def _handle_read_page(speak):
    try:
        body_text = _driver.find_element(By.TAG_NAME, "body").text.strip()
    except WebDriverException as e:
        speak("I couldn't read this page.")
        print(f"Read page error: {e}")
        return
    if not body_text:
        speak("This page doesn't seem to have any readable text.")
        return
    excerpt = body_text[:READ_PAGE_CHAR_LIMIT]
    print(f"\n📄 Full page text ({len(body_text)} chars):\n{body_text}\n")
    speak(excerpt)


def try_handle(text, speak):
    """
    If `text` matches a known browser-automation command, execute it and
    speak the result, then return True. Returns False if `text` isn't
    recognized, so the caller can fall through to pc_commands / chat.
    """
    t = text.strip()

    if LAUNCH_RE.match(t):
        _handle_launch(speak)
        return True

    if QUIT_RE.match(t):
        _handle_quit(speak)
        return True

    m = NAVIGATE_RE.match(t)
    if m:
        if _require_driver(speak):
            _handle_navigate(m.group("target"), speak)
        return True

    m = SEARCH_SITE_RE.match(t)
    if m:
        if _require_driver(speak):
            _handle_search(m.group("query"), m.group("site").lower(), speak)
        return True

    m = SEARCH_DEFAULT_RE.match(t)
    if m:
        if _require_driver(speak):
            _handle_search(m.group("query"), "google", speak)
        return True

    m = CLICK_RE.match(t)
    if m:
        if _require_driver(speak):
            _handle_click(m.group("target").strip(), speak)
        return True

    m = SCROLL_RE.match(t)
    if m:
        if _require_driver(speak):
            direction = m.group("direction").lower()
            direction = "top" if direction == "top" else direction
            _handle_scroll(direction, speak)
        return True

    if PRESS_ENTER_RE.match(t):
        if _require_driver(speak):
            _driver.switch_to.active_element.send_keys(Keys.RETURN)
            speak("Pressed enter.")
        return True

    m = TYPE_RE.match(t)
    if m:
        if _require_driver(speak):
            _handle_type(m.group("text").strip(), (m.group("field") or "").strip() or None, speak)
        return True

    if READ_PAGE_RE.match(t):
        if _require_driver(speak):
            _handle_read_page(speak)
        return True

    if BACK_RE.match(t):
        if _require_driver(speak):
            _driver.back()
            speak("Went back.")
        return True

    if FORWARD_RE.match(t):
        if _require_driver(speak):
            _driver.forward()
            speak("Went forward.")
        return True

    if REFRESH_RE.match(t):
        if _require_driver(speak):
            _driver.refresh()
            speak("Refreshed the page.")
        return True

    return False


def shutdown():
    """Make sure the Selenium browser (if any) is closed when the assistant exits."""
    global _driver
    if _driver is not None:
        try:
            _driver.quit()
        except Exception:
            pass
        _driver = None
