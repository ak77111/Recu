import os
import random
import re
import signal
import subprocess
import time
from pathlib import Path
from playwright.sync_api import sync_playwright
from playwright_stealth import stealth_sync

SITE_URL = os.environ.get("SITE_URL", "https://recu.me").rstrip("/")
RECU_CRED = os.environ.get("RECU_EMAIL_AND_PASSWORD", "").strip()

DOWNLOAD_DIR = Path("downloads")
DOWNLOAD_DIR.mkdir(exist_ok=True)
COOKIES_FILE = Path("cookies.txt")


def stop_screen_recording():
    pid_file = Path("rec.pid")
    if pid_file.exists():
        try:
            pid = int(pid_file.read_text().strip())
            os.kill(pid, signal.SIGINT)
            time.sleep(2)
            print("Screen recording safely stop ho gayi.")
        except ProcessLookupError:
            pass
        except Exception as e:
            print(f"Recording stop warning: {e}")


def export_netscape_cookies(context, filepath: Path):
    cookies = context.cookies()
    lines = ["# Netscape HTTP Cookie File\n"]
    for c in cookies:
        domain = c.get("domain", "")
        include_sub = "TRUE" if domain.startswith(".") else "FALSE"
        path = c.get("path", "/")
        secure = "TRUE" if c.get("secure", False) else "FALSE"
        expires = str(int(c.get("expires", 0))) if c.get("expires", -1) > 0 else "0"
        name = c.get("name", "")
        value = c.get("value", "")
        lines.append(f"{domain}\t{include_sub}\t{path}\t{secure}\t{expires}\t{name}\t{value}\n")
    filepath.write_text("".join(lines), encoding="utf-8")


def human_move_and_click(page, x: float, y: float):
    """Direct teleport ke bajaye natural mouse movement ke saath click kare."""
    page.mouse.move(
        x + random.uniform(-12, 12),
        y + random.uniform(-12, 12),
        steps=random.randint(8, 16),
    )
    time.sleep(random.uniform(0.15, 0.35))
    page.mouse.move(x, y, steps=random.randint(4, 8))
    time.sleep(random.uniform(0.1, 0.25))
    page.mouse.click(x, y)


def dismiss_popups(page):
    button_patterns = [
        r"accept all", r"accept", r"i agree", r"agree", r"continue",
        r"enter", r"i am 18", r"18\+", r"yes, i am", r"confirm", r"got it", r"ok"
    ]
    for pat in button_patterns:
        try:
            loc = page.locator("button:visible, a:visible, input[type='button']:visible, input[type='submit']:visible").filter(
                has_text=re.compile(pat, re.IGNORECASE)
            )
            if loc.count() > 0 and loc.first.is_visible(timeout=600):
                loc.first.click(timeout=1500)
                time.sleep(0.8)
        except Exception:
            continue


def wait_for_cloudflare(page, max_wait=65):
    """Cloudflare JS challenge ya Turnstile widget clear hone ka wait kare."""
    start = time.time()
    clicked_box = False

    while time.time() - start < max_wait:
        title = ""
        body_text = ""
        try:
            title = page.title().lower()
            body_text = page.locator("body").inner_text(timeout=2000).lower()
        except Exception:
            pass

        cf_signals = [
            "just a moment",
            "checking your browser",
            "verify you are human",
            "attention required",
            "performing security verification",
            "one more step",
        ]
        is_cf = any(k in title or k in body_text for k in cf_signals)

        if not is_cf:
            if time.time() - start > 3:
                print("Cloudflare verification pass ho gaya.")
            return True

        print(f"Cloudflare verification active hai... ({int(time.time() - start)}s)")

        # Agar Turnstile iframe screen par dikhe toh checkbox box par gentle click karein
        if not clicked_box or int(time.time() - start) % 12 == 0:
            try:
                for frame in page.frames:
                    if "challenges.cloudflare.com" in frame.url:
                        iframe_el = frame.frame_element()
                        box = iframe_el.bounding_box()
                        if box and box["width"] > 0 and box["height"] > 0:
                            # Turnstile checkbox aam taur par left side (~32px andar) hota hai
                            click_x = box["x"] + 32
                            click_y = box["y"] + box["height"] / 2
                            print(f"Turnstile checkbox par click try kar rahe hain ({int(click_x)}, {int(click_y)})...")
                            human_move_and_click(page, click_x, click_y)
                            clicked_box = True
                            break
            except Exception:
                pass

        time.sleep(3)

    print("Warning: Cloudflare wait timeout ho gaya, aage check kar rahe hain.")
    return False


def open_favorites_or_likes(page):
    """Login ke baad Favorites ya Likes page khole."""
    fav_pattern = re.compile(r"favou?rites?|likes?|liked|saved|bookmarks?", re.IGNORECASE)

    # 1. Pehle direct visible link/button check karein
    direct = page.locator("a:visible, button:visible, li:visible").filter(has_text=fav_pattern)
    if direct.count() > 0:
        print("Direct Favorites/Likes link mila, click kar rahe hain...")
        direct.first.click(force=True)
        time.sleep(4)
        wait_for_cloudflare(page)
        return True

    # 2. Agar menu ya profile dropdown ke andar ho toh usko kholein
    menu_selectors = [
        "button[aria-label*='menu' i]:visible",
        "button[class*='menu' i]:visible",
        "button[class*='hamburger' i]:visible",
        "[class*='profile' i]:visible",
        "[class*='account' i]:visible",
        "[class*='user' i]:visible",
        "header button:has(svg):visible",
        "nav button:has(svg):visible",
    ]
    for sel in menu_selectors:
        try:
            el = page.locator(sel).last
            if el.is_visible(timeout=1200):
                el.click()
                time.sleep(1.5)
                direct = page.locator("a:visible, button:visible, li:visible").filter(has_text=fav_pattern)
                if direct.count() > 0:
                    print(f"Menu ({sel}) ke andar Favorites/Likes mila, click kar rahe hain...")
                    direct.first.click(force=True)
                    time.sleep(4)
                    wait_for_cloudflare(page)
                    return True
        except Exception:
            continue

    # 3. Fallback: common URL paths check karein
    for path in ["/favorites", "/likes", "/liked", "/account/favorites", "/user/favorites"]:
        target = f"{SITE_URL}{path}"
        print(f"Fallback Favorites URL try kar rahe hain: {target}")
        resp = page.goto(target, wait_until="domcontentloaded", timeout=30000)
        time.sleep(3)
        wait_for_cloudflare(page)
        if resp and resp.status < 400 and "404" not in page.title().lower():
            return True

    return False


def click_top_liked_video(page, context):
    """Favorites/Likes page par sabse upar wali video thumbnail par click kare."""
    time.sleep(2)
    pages_before = len(context.pages)

    candidate = page.evaluate("""() => {
        const items = [];
        const nodes = document.querySelectorAll('img, video, [class*="thumb" i], [class*="poster" i], [class*="video" i], [style*="background-image"]');

        for (const el of nodes) {
            const rect = el.getBoundingClientRect();
            const style = window.getComputedStyle(el);
            if (style.visibility === 'hidden' || style.display === 'none' || parseFloat(style.opacity) === 0) continue;

            if (rect.width < 120 || rect.height < 65) continue;
            if (rect.top < 75) continue;
            if (el.closest('header, nav')) continue;

            const isRoundAvatar = style.borderRadius.includes('50%') || style.borderRadius.includes('9999');
            if (isRoundAvatar && rect.width < 220) continue;

            items.push({
                x: rect.left + rect.width / 2,
                y: rect.top + rect.height / 2,
                top: rect.top,
                left: rect.left,
                width: rect.width,
                height: rect.height,
                tag: el.tagName
            });
        }

        items.sort((a, b) => (a.top - b.top) || (a.left - b.left));
        return items.length > 0 ? items[0] : null;
    }""")

    if candidate:
        print(
            f"Liked video thumbnail mila ({candidate['tag']} {int(candidate['width'])}x{int(candidate['height'])} "
            f"at x={int(candidate['x'])}, y={int(candidate['y'])}), click kar rahe hain..."
        )
        if candidate["y"] > 650:
            page.mouse.wheel(0, int(candidate["y"] - 300))
            time.sleep(1)
            return click_top_liked_video(page, context)

        human_move_and_click(page, candidate["x"], candidate["y"])
        time.sleep(4)
    else:
        fallback_selectors = [
            "a[href*='video' i]:visible",
            "a[href*='watch' i]:visible",
            "a[href*='play' i]:visible",
            "main a:has(img):visible",
        ]
        for sel in fallback_selectors:
            loc = page.locator(sel)
            if loc.count() > 0:
                try:
                    loc.first.scroll_into_view_if_needed()
                    loc.first.click(force=True)
                    print(f"Fallback video link click hua: {sel}")
                    time.sleep(4)
                    break
                except Exception:
                    continue

    if len(context.pages) > pages_before:
        new_page = context.pages[-1]
        new_page.wait_for_load_state("domcontentloaded", timeout=15000)
        print(f"Naya tab khula: {new_page.url}")
        return new_page

    wait_for_cloudflare(page)
    return page


def trigger_video_play(page, captured_urls):
    dismiss_popups(page)

    play_selectors = [
        "button[aria-label*='play' i]:visible",
        ".vjs-big-play-button:visible",
        ".plyr__control--overlaid:visible",
        ".jw-display-icon-container:visible",
        "[class*='play-btn' i]:visible",
        "[class*='play-button' i]:visible",
        "button:visible:has-text('Play')",
        "video:visible",
    ]

    for frame in [page] + [f for f in page.frames if f != page.main_frame]:
        if captured_urls:
            return
        for sel in play_selectors:
            if captured_urls:
                return
            try:
                loc = frame.locator(sel).first
                if loc.is_visible(timeout=1500):
                    print(f"Play button click kar rahe hain ({sel})...")
                    loc.scroll_into_view_if_needed()
                    loc.click(force=True, timeout=2000)
                    time.sleep(4)
            except Exception:
                continue

    if not captured_urls:
        try:
            vbox = page.evaluate("""() => {
                const v = document.querySelector('video');
                if (!v) return null;
                v.muted = true;
                v.play().catch(() => {});
                const r = v.getBoundingClientRect();
                return { x: r.left + r.width / 2, y: r.top + r.height / 2, w: r.width, h: r.height };
            }""")
            if vbox and vbox["w"] > 50 and vbox["h"] > 50:
                human_move_and_click(page, vbox["x"], vbox["y"])
                time.sleep(4)
        except Exception:
            pass


def main():
    print(f"RECU_EMAIL_AND_PASSWORD length: {len(RECU_CRED)}")
    if not RECU_CRED:
        raise RuntimeError("RECU_EMAIL_AND_PASSWORD secret khali hai!")

    captured_urls = []
    user_agent = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/129.0.0.0 Safari/537.36"
    )

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=False,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--window-size=1280,720",
            ],
        )
        context = browser.new_context(
            viewport={"width": 1280, "height": 720},
            user_agent=user_agent,
            locale="en-US",
        )

        def handle_response(response):
            url = response.url
            ctype = response.headers.get("content-type", "").lower()
            if any(ext in url.lower() for ext in [".m3u8", ".mpd", ".mp4"]) or "mpegurl" in ctype or "video/" in ctype:
                if "blob:" not in url and url not in captured_urls:
                    print(f"Captured media URL: {url[:120]}")
                    captured_urls.append(url)

        def attach_listeners(target_page):
            target_page.on("response", handle_response)

        context.on("page", attach_listeners)
        page = context.new_page()
        attach_listeners(page)
        stealth_sync(page)

        # 1. Website kholein aur Cloudflare clear hone ka wait karein
        print(f"Opening {SITE_URL} ...")
        page.goto(SITE_URL, wait_until="domcontentloaded", timeout=60000)
        time.sleep(3)
        wait_for_cloudflare(page, max_wait=65)
        dismiss_popups(page)

        # 2. Login page kholein aur same credential email + password dono mein bharein
        login_trigger = page.locator("a:visible, button:visible").filter(
            has_text=re.compile(r"log\s*in|sign\s*in", re.IGNORECASE)
        )
        if page.locator("input[type='password']:visible").count() == 0 and login_trigger.count() > 0:
            login_trigger.first.click()
            time.sleep(3)
            wait_for_cloudflare(page, max_wait=45)
            dismiss_popups(page)

        pass_input = page.locator("input[type='password']:visible").first
        pass_input.wait_for(state="visible", timeout=20000)

        email_input = page.locator(
            "input[type='email']:visible, input[name*='email' i]:visible, input[name*='user' i]:visible, input[placeholder*='email' i]:visible, input[placeholder*='user' i]:visible"
        ).first
        if email_input.count() == 0:
            email_input = page.locator("form input[type='text']:visible").first

        email_input.click()
        email_input.type(RECU_CRED, delay=random.randint(35, 75))
        time.sleep(0.5)

        pass_input.click()
        pass_input.type(RECU_CRED, delay=random.randint(35, 75))
        time.sleep(0.5)

        submit_btn = page.locator(
            "form button[type='submit']:visible, form input[type='submit']:visible, button:visible:has-text('Log in'), button:visible:has-text('Sign in'), button:visible:has-text('Login')"
        ).first
        if submit_btn.count() > 0:
            submit_btn.click()
        else:
            pass_input.press("Enter")

        print("Login submit kiya, dashboard load hone ka wait...")
        time.sleep(5)
        wait_for_cloudflare(page, max_wait=45)
        dismiss_popups(page)

        # 3. Favorites / Likes section kholein
        if not open_favorites_or_likes(page):
            raise RuntimeError("Favorites/Likes section nahi mila. Debug screen recording check karein.")

        # 4. Liked video par click karein
        page = click_top_liked_video(page, context)

        # 5. Video play trigger karein
        if not captured_urls:
            trigger_video_play(page, captured_urls)

        # Stream URL capture wait
        for _ in range(15):
            if captured_urls:
                break
            for frame in page.frames:
                try:
                    src = frame.evaluate("""() => {
                        const v = document.querySelector('video');
                        if (v && v.currentSrc && !v.currentSrc.startsWith('blob:')) return v.currentSrc;
                        const s = document.querySelector('video source');
                        return s ? s.src : null;
                    }""")
                    if src:
                        captured_urls.append(src)
                        break
                except Exception:
                    continue
            time.sleep(1)

        referer = page.url
        export_netscape_cookies(context, COOKIES_FILE)
        browser.close()

    if not captured_urls:
        raise RuntimeError("Koi direct video ya m3u8 stream URL capture nahi hua. Debug screen recording check karein.")

    best_url = next((u for u in captured_urls if "master" in u.lower() and ".m3u8" in u.lower()), None)
    if not best_url:
        best_url = next((u for u in captured_urls if ".m3u8" in u.lower()), captured_urls[0])

    print(f"Final selected stream URL: {best_url}")
    stop_screen_recording()

    # 6. yt-dlp se 1080p ya usse kam (less than or equal to 1080p) quality download karein
    output_template = str(DOWNLOAD_DIR / "recu_liked_%(id)s.%(ext)s")

    cmd = [
        "yt-dlp",
        "--cookies", str(COOKIES_FILE),
        "--user-agent", user_agent,
        "--referer", referer,
        "--impersonate", "chrome",
        "-f", "bv*[height<=1080]+ba/b[height<=1080]/bv*+ba/b",
        "-S", "res:1080,fps,br",
        "--merge-output-format", "mp4",
        "--concurrent-fragments", "8",
        "--retries", "10",
        "--fragment-retries", "10",
        "-o", output_template,
        best_url,
    ]

    print("yt-dlp download shuru ho raha hai (<=1080p)...")
    subprocess.run(cmd, check=True)
    print("Download complete!")


if __name__ == "__main__":
    main()
      
