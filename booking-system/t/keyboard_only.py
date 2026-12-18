# Keyboard-only run: sign in, book a time and take a token using Tab, Shift+Tab, Enter and typing.
# No mouse and no scripted clicks. The script only *reads* which element has focus, to know when to stop tabbing.
#   python t/keyboard_only.py http://127.0.0.1:5000
import sys, time, datetime
from playwright.sync_api import sync_playwright as P

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5000"
APP = BASE + ("/app.html" if BASE.endswith(":8099") or "github.io" in BASE else "/app")
log = [f"Keyboard-only run: no mouse used", datetime.datetime.now().strftime("%a %d %b %Y %H:%M:%S"), f"Address: {APP}"]
FOCUS = "() => { const e = document.activeElement; return e ? [e.tagName, e.id, (e.innerText || e.getAttribute('aria-label') || e.closest('label')?.innerText || '').trim().replace(/\\s+/g, ' ').slice(0, 60), e.disabled, e.name || '', e.value || ''] : null }"

def tab_to(g, test, what, limit=120):
    for n in range(1, limit + 1):
        g.keyboard.press("Tab"); g.wait_for_timeout(40)
        f = g.evaluate(FOCUS)
        if f and test(f):
            log.append(f"Reached {what} with {n} Tab presses")
            return n
    raise SystemExit(f"FAILED: could not reach {what} by keyboard within {limit} Tab presses")

def enter(g, wait=900):
    g.keyboard.press("Enter"); g.wait_for_timeout(wait)

with P() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    g = b.new_page(viewport={"width": 1280, "height": 900}, reduced_motion="reduce")
    g.goto(APP); g.wait_for_selector("#f")
    tab_to(g, lambda f: f[1] == "username", "the username box")
    g.keyboard.type("patient"); g.keyboard.press("Tab"); g.keyboard.type("Clinic-demo-1")
    enter(g, 1500)
    g.wait_for_selector("#out:not([hidden])")
    log.append("Signed in with Enter: " + g.locator("h1").first.inner_text().strip())

    tab_to(g, lambda f: f[0] == "BUTTON" and f[2].startswith("Book a time"), "the Book a time tab")
    enter(g)
    tab_to(g, lambda f: f[4] == "date", "the calendar (radio group of days)")
    g.keyboard.press("ArrowRight"); g.wait_for_timeout(900)
    f = g.evaluate(FOCUS); log.append(f"Moved to the next free day with the Right arrow: {f[5]} ({f[2]})")
    tab_to(g, lambda f: f[4] not in ("date", "type_id", "clinician_id", "") and f[0] == "INPUT" and not f[3], "the free times (radio group)")
    f = g.evaluate(FOCUS); g.keyboard.press("Space"); g.wait_for_timeout(300)
    log.append(f"Chose the time {f[2]} with Space")
    tab_to(g, lambda f: f[0] == "BUTTON" and f[2].lower().startswith("book"), "the Book this visit button")
    enter(g, 1500)
    log.append(g.locator("#msg").inner_text().strip())

    tab_to(g, lambda f: f[0] == "BUTTON" and f[2].startswith("Get a token"), "the Get a token tab")
    enter(g)
    tab_to(g, lambda f: f[0] == "BUTTON" and f[2].lower().startswith("take a token"), "a Take a token button")
    enter(g, 1500)
    log.append(g.locator("#msg").inner_text().strip())
    b.close()

out = "\n".join(log) + "\n"
print(out, end="")
open("05_keyboard_only.txt", "w").write(out)
