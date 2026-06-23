import os
import sys
import time
from io import BytesIO
from time import sleep

from PIL import Image
from selenium import webdriver
from selenium.webdriver import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC

# The whole game is drawn on a single <canvas>, so there is no DOM to query --
# we click blind pixel offsets measured from the canvas CENTER, and we read
# back canvas pixels to know WHEN the UI is ready. This replaces the old fixed
# sleep()s, which raced the (network-dependent) login-form render and silently
# failed: clicks/keystrokes landed on an unrendered form, login never happened,
# yet the script still printed "login completed".
GAME_URL = "https://game.maj-soul.net/1/"

# canvas-center-relative click targets (verified by screenshot overlay)
EMAIL_OFF = (350, -135)
PASS_OFF = (350, -50)
LOGIN_OFF = (350, 60)

DEBUG = os.environ.get("DEBUG") == "1"
DEBUG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "debug")
_shot = [0]


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def shot(driver, name):
    if not DEBUG:
        return
    os.makedirs(DEBUG_DIR, exist_ok=True)
    _shot[0] += 1
    path = os.path.join(DEBUG_DIR, f"{_shot[0]:02d}_{name}.png")
    driver.save_screenshot(path)
    log(f"  shot {os.path.basename(path)}")


def canvas_center(driver):
    """Return (cx, cy, dpr): canvas center in CSS px + device pixel ratio."""
    g = driver.execute_script("""
        var c = document.querySelector('canvas');
        if (!c) return null;
        var r = c.getBoundingClientRect();
        return [r.left + r.width / 2, r.top + r.height / 2, window.devicePixelRatio];
    """)
    return g


def pixel(driver, xoff, yoff):
    """Sample the canvas pixel at center+(xoff,yoff). Returns (r,g,b)."""
    cx, cy, dpr = canvas_center(driver)
    im = Image.open(BytesIO(driver.get_screenshot_as_png())).convert("RGB")
    x = int((cx + xoff) * dpr)
    y = int((cy + yoff) * dpr)
    x = max(0, min(im.width - 1, x))
    y = max(0, min(im.height - 1, y))
    return im.getpixel((x, y))


def login_button_gold(px):
    """True if the pixel looks like the gold '進入遊戲' button.
    Gold on the login screen reads ~(145,125,93): warm, low blue.
    When the form has not rendered it is ~black; after login it turns into
    high-blue loading art -- both fail this test."""
    r, g, b = px
    return r > 110 and b < 120 and (r - b) > 30 and g > 80


def wait_until(driver, predicate, timeout, poll=2.0, need=2, desc=""):
    """Poll predicate(driver) until it is True `need` times in a row, or timeout.
    Returns True on success, False on timeout."""
    deadline = time.time() + timeout
    hits = 0
    while time.time() < deadline:
        ok = False
        try:
            ok = predicate(driver)
        except Exception:
            ok = False
        hits = hits + 1 if ok else 0
        if hits >= need:
            return True
        sleep(poll)
    log(f"  TIMEOUT waiting for: {desc}")
    return False


def click(driver, screen, xoff, yoff):
    ActionChains(driver).move_to_element_with_offset(screen, xoff, yoff).click().perform()


def login_one(index, email, passwd):
    options = webdriver.ChromeOptions()
    options.add_argument("--headless=new")
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--window-size=1280,800")
    # --headless=new can route page audio to the system; mute this Chrome
    # instance so the Majsoul login BGM stays silent (does not touch system audio).
    options.add_argument("--mute-audio")
    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    options.add_experimental_option("useAutomationExtension", False)

    driver = webdriver.Chrome(options=options)
    try:
        driver.get(GAME_URL)
        log(f"Account {index} loading game...")
        screen = WebDriverWait(driver, 60).until(
            EC.presence_of_element_located((By.TAG_NAME, "canvas"))
        )
        shot(driver, "canvas")

        # 1. WAIT until the login form is actually rendered (gold button visible).
        if not wait_until(driver,
                          lambda d: login_button_gold(pixel(d, *LOGIN_OFF)),
                          timeout=120, desc="login form to render"):
            shot(driver, "form_timeout")
            raise RuntimeError("login form never rendered (network/asset load too slow)")
        log(f"Account {index} login form ready")
        shot(driver, "form_ready")

        # 2. Enter credentials (form is confirmed present, so clicks land correctly).
        click(driver, screen, *EMAIL_OFF)
        sleep(0.5)
        ActionChains(driver).send_keys(email).perform()
        sleep(0.5)
        click(driver, screen, *PASS_OFF)
        sleep(0.5)
        ActionChains(driver).send_keys(passwd).perform()
        sleep(0.5)
        shot(driver, "credentials_filled")

        # 3. Click login, then VERIFY we actually left the login screen.
        click(driver, screen, *LOGIN_OFF)
        log(f"Account {index} submitted login, verifying...")
        left_login = wait_until(driver,
                               lambda d: not login_button_gold(pixel(d, *LOGIN_OFF)),
                               timeout=60, need=3, desc="leaving the login screen")
        shot(driver, "after_login")
        if not left_login:
            shot(driver, "login_failed")
            raise RuntimeError("login did not go through -- still on login screen "
                               "(check credentials / network / click offsets)")
        log(f"Account {index} login SUCCESS, entering lobby...")

        # 4. Claim the monthly-card daily reward. A successful login already
        #    grants it server-side, and the reward popup appears centered ~15s
        #    after login ('click anywhere' collects it). We click the center
        #    repeatedly over a generous window so the claim lands regardless of
        #    how slow the lobby is to load. Center clicks are safe -- the
        #    match-mode buttons are on the right edge, so this never starts a game.
        sleep(5)
        shot(driver, "lobby")
        for k in range(12):
            click(driver, screen, 0, 0)
            sleep(2.5)
            shot(driver, f"claim_{k + 1}")
        sleep(2)
        shot(driver, "final")
        log(f"Account {index} done (monthly-card reward claimed)")
    finally:
        driver.quit()


def read_creds_file():
    """Local convenience: read ./.creds (email line, password line). {} if absent."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".creds")
    if not os.path.exists(path):
        return None, None
    lines = [l.strip() for l in open(path, encoding="utf-8") if l.strip() and not l.startswith("#")]
    return (lines[0] if len(lines) >= 1 else None,
            lines[1] if len(lines) >= 2 else None)


def main():
    args = sys.argv[1:]
    if args:
        n = len(args) // 2
        emails = args[:n]
        passwds = args[n:]
    else:
        # local run: env vars or .creds file
        e = os.environ.get("MAJ_EMAIL")
        p = os.environ.get("MAJ_PASSWD")
        if not (e and p):
            e, p = read_creds_file()
        emails = [e] if e else []
        passwds = [p] if p else []

    if not emails:
        print("No credentials. Usage: python login.py <email...> <passwd...>")
        sys.exit(1)

    print(f"Config {len(emails)} accounts")
    failures = 0
    for i, (email, passwd) in enumerate(zip(emails, passwds), start=1):
        print("----------------------------")
        try:
            login_one(i, email, passwd)
        except Exception as exc:
            failures += 1
            log(f"Account {i} FAILED: {exc}")
    if failures:
        sys.exit(1)


if __name__ == "__main__":
    main()
