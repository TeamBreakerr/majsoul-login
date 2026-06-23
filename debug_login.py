"""
Instrumented debug version of login.py.

Goal: SEE what the headless bot sees at every stage, and verify that the
blind canvas-relative click coordinates actually land on the login form
fields / the post-login monthly-card popup.

Usage:
    # Coordinate check only (no login, no credentials needed):
    python debug_login.py

    # Full flow with credentials:
    python debug_login.py <email> <passwd>

Artifacts are written to ./debug/ as numbered PNGs + a log.
"""
import os
import sys
import time
from time import sleep

from selenium import webdriver
from selenium.webdriver import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC

DEBUG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "debug")
os.makedirs(DEBUG_DIR, exist_ok=True)

HEADLESS = os.environ.get("HEADLESS", "1") != "0"
PRE_WAIT = int(os.environ.get("PRE_WAIT", "60"))    # wait after canvas before login
POST_WAIT = int(os.environ.get("POST_WAIT", "60"))  # watch window after login click
CLICK = os.environ.get("CLICK", "none")             # none | center | multi

# The three blind clicks from the original login.py (offset from canvas CENTER)
CLICKS = {
    "email":    (350, -135),
    "password": (350, -50),
    "login":    (350, 60),
}

def read_creds_file():
    """Read ./.creds . Accepts `EMAIL=..` / `PASSWD=..` lines, or just two
    plain lines (email then password). Returns {} if absent."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".creds")
    if not os.path.exists(path):
        return {}
    out, plain = {}, []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" in line:
                k, v = line.split("=", 1)
                k = k.strip().lower()
                if k in ("email", "maj_email"):
                    out["email"] = v.strip()
                elif k in ("passwd", "password", "maj_passwd"):
                    out["passwd"] = v.strip()
            else:
                plain.append(line)
    if "email" not in out and len(plain) >= 1:
        out["email"] = plain[0]
    if "passwd" not in out and len(plain) >= 2:
        out["passwd"] = plain[1]
    return out

_step = [0]
def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)

def shot(driver, name, markers=None):
    """Save a screenshot. If markers given (list of (x_off,y_off,label,color)
    relative to canvas center), overlay dots so we can see where clicks land."""
    _step[0] += 1
    n = _step[0]
    # canvas geometry in the viewport
    rect = driver.execute_script("""
        var c = document.querySelector('canvas');
        if (!c) return null;
        var r = c.getBoundingClientRect();
        return {left:r.left, top:r.top, width:r.width, height:r.height,
                dpr: window.devicePixelRatio,
                cw: c.width, ch: c.height,
                iw: window.innerWidth, ih: window.innerHeight};
    """)
    overlay_ids = []
    if markers and rect:
        cx = rect["left"] + rect["width"] / 2
        cy = rect["top"] + rect["height"] / 2
        for (xo, yo, label, color) in markers:
            px, py = cx + xo, cy + yo
            oid = driver.execute_script("""
                var d = document.createElement('div');
                d.style.cssText = 'position:fixed;left:'+(arguments[0]-9)+'px;top:'+(arguments[1]-9)+'px;'
                  + 'width:18px;height:18px;border-radius:50%;background:'+arguments[2]+';'
                  + 'border:2px solid white;z-index:999999;pointer-events:none;'
                  + 'box-shadow:0 0 4px black;';
                var t = document.createElement('div');
                t.textContent = arguments[3];
                t.style.cssText='position:fixed;left:'+(arguments[0]+12)+'px;top:'+(arguments[1]-8)+'px;'
                  + 'color:'+arguments[2]+';font:bold 14px sans-serif;z-index:999999;pointer-events:none;'
                  + 'text-shadow:0 0 3px white,0 0 3px white;';
                document.body.appendChild(d); document.body.appendChild(t);
                window.__m = window.__m || []; window.__m.push(d); window.__m.push(t);
                return 1;
            """, px, py, color, label)
    path = os.path.join(DEBUG_DIR, f"{n:02d}_{name}.png")
    driver.save_screenshot(path)
    # clean overlays
    driver.execute_script("(window.__m||[]).forEach(e=>e.remove()); window.__m=[];")
    log(f"shot {n:02d}_{name}.png  rect={rect}")
    return path

def main():
    args = sys.argv[1:]
    # Prefer env vars / a local .creds file so the password is never echoed
    # into the shell transcript. Fallback to CLI args for convenience.
    creds = read_creds_file()
    email = os.environ.get("MAJ_EMAIL") or creds.get("email") or (args[0] if len(args) >= 1 else None)
    passwd = os.environ.get("MAJ_PASSWD") or creds.get("passwd") or (args[1] if len(args) >= 2 else None)
    do_login = bool(email and passwd)
    log(f"do_login={do_login} headless={HEADLESS}")

    options = webdriver.ChromeOptions()
    if HEADLESS:
        options.add_argument("--headless=new")
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--window-size=1280,800")
    options.add_argument("--mute-audio")
    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    options.add_experimental_option("useAutomationExtension", False)

    driver = webdriver.Chrome(options=options)
    try:
        driver.get("https://game.maj-soul.net/1/")
        log("loading game...")
        screen = WebDriverWait(driver, 60).until(
            EC.presence_of_element_located((By.TAG_NAME, "canvas"))
        )
        shot(driver, "canvas_present")

        # Watch the game load (original sleeps a flat 60s here)
        step = max(5, PRE_WAIT // 4)
        t = 0
        while t < PRE_WAIT:
            sleep(min(step, PRE_WAIT - t))
            t += step
            shot(driver, f"loading_{t}s")

        # Show where the 3 blind clicks will land on the login screen
        markers = [
            (*CLICKS["email"], "EMAIL", "red"),
            (*CLICKS["password"], "PASS", "orange"),
            (*CLICKS["login"], "LOGIN", "lime"),
        ]
        shot(driver, "login_screen_with_click_targets", markers=markers)

        if not do_login:
            log("no credentials -> stopping after coordinate check")
            return

        # ---- replicate original login flow, with screenshots ----
        ActionChains(driver).move_to_element_with_offset(screen, *CLICKS["email"]).click().perform()
        sleep(1)
        shot(driver, "after_email_field_click")
        ActionChains(driver).send_keys(email).perform()
        sleep(1)
        shot(driver, "after_type_email")

        ActionChains(driver).move_to_element_with_offset(screen, *CLICKS["password"]).click().perform()
        sleep(1)
        ActionChains(driver).send_keys(passwd).perform()
        sleep(1)
        shot(driver, "after_type_password")

        ActionChains(driver).move_to_element_with_offset(screen, *CLICKS["login"]).click().perform()
        log("clicked login, entering game...")

        # Watch the post-login sequence closely (lobby load + popups + monthly card)
        n = POST_WAIT // 5
        for t in range(1, n + 1):
            sleep(5)
            # optionally click the screen to dismiss/claim the reward popup
            if CLICK != "none":
                # click at the canvas center (where the monthly-card popup sits)
                ActionChains(driver).move_to_element_with_offset(screen, 0, 0).click().perform()
                if CLICK == "multi":
                    sleep(0.4)
                    ActionChains(driver).move_to_element_with_offset(screen, 0, 0).click().perform()
            shot(driver, f"post_login_{t*5}s{'_CLICK' if CLICK!='none' else ''}")
    finally:
        shot(driver, "final")
        driver.quit()
        log("done")

if __name__ == "__main__":
    main()
