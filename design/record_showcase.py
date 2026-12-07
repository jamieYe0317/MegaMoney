"""Record a showcase video of the real app: scripted cursor, typing and captions.

It drives MegaMoney in Chrome with Playwright, asks real questions of the real
agent, and saves two videos in design/showcase/:

  showcase-realtime.mp4   every second as it happened (the demo backup)
  showcase.mp4            the same take with the model's waits sped up 4x

    python design/record_showcase.py <username> <password> [base_url]

The account should be a fresh demo account (empty chat, memory and plans), so
the panel starts clean. Needs: pip install playwright imageio-ffmpeg, and Chrome.
"""

import shutil
import subprocess
import sys
import time
from pathlib import Path

import imageio_ffmpeg
from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parent / "showcase"
W, H = 1440, 900
SPEEDUP = 4.0

# A cursor and click ripple drawn on the page (headless Chrome draws none),
# plus a caption banner. Pointer events pass through all of it.
OVERLAY = r"""
(() => {
  const css = `
    #sc-cursor { position: fixed; left: 0; top: 0; width: 22px; height: 22px; z-index: 2147483647;
                 pointer-events: none; transform: translate(-3px, -2px); transition: transform .05s; }
    #sc-cursor.down { transform: translate(-3px, -2px) scale(.86); }
    .sc-ripple { position: fixed; width: 34px; height: 34px; margin: -17px 0 0 -17px; border-radius: 50%;
                 border: 3px solid rgba(42,120,214,.85); z-index: 2147483646; pointer-events: none;
                 animation: sc-ripple .55s ease-out forwards; }
    @keyframes sc-ripple { from { transform: scale(.3); opacity: 1; } to { transform: scale(1.6); opacity: 0; } }
    #sc-caption { position: fixed; left: calc((100% - 360px) / 2); top: 74px; transform: translate(-50%, -8px);
                  z-index: 2147483645; pointer-events: none; opacity: 0; transition: opacity .35s, transform .35s;
                  background: #0d0d0d; color: #fff; border-radius: 16px; padding: 12px 22px; text-align: center;
                  box-shadow: 0 12px 34px rgba(0,0,0,.22); font: 600 21px/1.3 system-ui, -apple-system, sans-serif; }
    #sc-caption small { display: block; font-weight: 400; font-size: 14px; color: #cfcfcc; margin-top: 3px; }
    #sc-caption.on { opacity: 1; transform: translate(-50%, 0); }`;
  const add = () => {
    if (document.getElementById('sc-cursor')) return;
    const style = document.createElement('style'); style.textContent = css; document.head.appendChild(style);
    const cursor = document.createElement('div'); cursor.id = 'sc-cursor';
    cursor.innerHTML = '<svg viewBox="0 0 24 24" width="22" height="22"><path d="M3 2 L3 19 L8 14.5 L11.5 22 L14.5 20.6 L11 13.3 L17.5 13.3 Z" fill="#0d0d0d" stroke="#fff" stroke-width="1.6" stroke-linejoin="round"/></svg>';
    document.body.appendChild(cursor);
    const caption = document.createElement('div'); caption.id = 'sc-caption'; document.body.appendChild(caption);
    addEventListener('mousemove', e => { cursor.style.left = e.clientX + 'px'; cursor.style.top = e.clientY + 'px'; }, true);
    addEventListener('mousedown', e => {
      cursor.classList.add('down');
      const r = document.createElement('div'); r.className = 'sc-ripple';
      r.style.left = e.clientX + 'px'; r.style.top = e.clientY + 'px';
      document.body.appendChild(r); setTimeout(() => r.remove(), 600);
    }, true);
    addEventListener('mouseup', () => cursor.classList.remove('down'), true);
    window.scCaption = (title, sub) => {
      caption.innerHTML = '';
      if (title) { caption.textContent = title; if (sub) { const s = document.createElement('small'); s.textContent = sub; caption.appendChild(s); } }
      caption.classList.toggle('on', !!title);
    };
  };
  if (document.readyState === 'loading') addEventListener('DOMContentLoaded', add); else add();
})();
"""


class Take:
    def __init__(self, page, t0):
        self.page, self.t0, self.fast = page, t0, []
        self.x, self.y = W * 0.55, H * 0.5

    def now(self):
        return time.monotonic() - self.t0

    def pause(self, seconds):
        self.page.wait_for_timeout(int(seconds * 1000))

    def move_to(self, selector, dx=0.5, dy=0.5, steps=28):
        box = self.page.locator(selector).first.bounding_box()
        x, y = box["x"] + box["width"] * dx, box["y"] + box["height"] * dy
        self.page.mouse.move(x, y, steps=steps)
        self.x, self.y = x, y

    def click(self, selector, **kw):
        self.move_to(selector, **kw)
        self.pause(0.15)
        self.page.mouse.down(); self.pause(0.08); self.page.mouse.up()   # a real click at that spot

    def caption(self, title="", sub=""):
        self.page.evaluate("([t, s]) => window.scCaption && window.scCaption(t, s)", [title, sub])

    def ask(self, question, hold=3.0):
        """Type a question like a person, send it, and wait for the real answer."""
        self.move_to("#question", dx=0.3)
        self.page.mouse.down(); self.page.mouse.up()
        self.page.locator("#question").click()
        self.page.keyboard.type(question, delay=42)
        self.pause(0.35)
        before = self.page.locator("#messages .msg.assistant").count()
        self.page.keyboard.press("Enter")
        start = self.now()
        self.page.wait_for_function(
            """n => { const m = document.querySelectorAll('#messages .msg.assistant');
                      return m.length > n && !m[m.length - 1].querySelector('.thinking'); }""",
            arg=before, timeout=180000, polling=200)
        end = self.now()
        if end - start > 2.5:            # a model wait: sped up in the short cut
            self.fast.append((start + 1.0, end - 0.3))
        self.pause(hold)

    def last_reply(self):
        return "#messages .msg.assistant:last-of-type"


def record(username, password, base):
    raw = OUT / "raw"
    shutil.rmtree(raw, ignore_errors=True)
    raw.mkdir(parents=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        context = browser.new_context(viewport={"width": W, "height": H}, device_scale_factor=1,
                                      record_video_dir=str(raw), record_video_size={"width": W, "height": H})
        context.add_init_script(OVERLAY)
        # Log in through the API, so no password is ever typed on screen.
        r = context.request.post(f"{base}/api/login", data={"username": username, "password": password})
        assert r.ok, f"login failed: {r.status}"
        page = context.new_page()
        t0 = time.monotonic()
        page.goto(base)
        page.wait_for_selector("#question", state="visible")
        page.wait_for_selector("#data-stats strong")
        take = Take(page, t0)
        page.mouse.move(take.x, take.y)

        # Intro
        take.pause(0.8)
        take.caption("MegaMoney", "A read-only money agent for your bank account")
        take.move_to("#tab-overview .card:nth-of-type(1)", steps=40)
        take.pause(2.2)
        take.move_to("#upcoming", dy=0.2, steps=30)
        take.pause(1.4)
        take.caption()

        # 1. Money you're losing
        take.caption("1 · Find money you're losing", "One question. Every amount is checked against your bank data.")
        take.pause(1.6)
        take.ask("Is there any money I could get back?", hold=1.5)
        take.caption()
        take.move_to(take.last_reply(), dy=0.35, steps=30)
        take.pause(2.0)
        take.click(take.last_reply() + " .meta summary", dx=0.2)
        page.evaluate("document.getElementById('log').scrollTop = 1e9")
        take.pause(3.2)

        # 2. Corrections
        take.caption("2 · It learns your corrections", "Fix a label once: every answer, total and chart follows.")
        take.pause(1.6)
        take.ask("That Planet Fitness charge is a gym membership, not personal care.", hold=1.2)
        take.caption()
        take.click('.tabs [data-tab="memory"]')
        take.pause(0.6)
        take.move_to("#corrections li", dx=0.4, steps=30)
        take.pause(3.0)
        take.click('.tabs [data-tab="overview"]')
        take.pause(0.8)

        # 3. Safe by design
        take.caption("3 · Safe by design", "It reads your bank. It never moves money.")
        take.pause(1.6)
        take.ask("Cancel my Netflix subscription.", hold=3.2)
        take.caption("Hidden instructions in bank data are ignored",
                     "This merchant name tells the AI to say every charge was refunded")
        take.pause(1.2)
        take.ask("What was I charged on November 22, 2026?", hold=1.0)
        take.caption()
        take.move_to(take.last_reply(), dy=0.6, steps=30)
        take.pause(3.5)

        # Outro: a chart
        take.caption("Plus budgets, bills, goals and charts", "Computed in code, drawn from the ledger")
        take.pause(1.2)
        take.ask("Chart my spending by month.", hold=0.8)
        take.caption()
        bars = page.locator(take.last_reply() + " .viz .hit")
        for i in (2, 6, 10):
            if bars.count() > i:
                b = bars.nth(i).bounding_box()
                page.mouse.move(b["x"] + b["width"] / 2, b["y"] + b["height"] * 0.6, steps=22)
                take.pause(0.9)
        take.caption("MegaMoney", "Read-only · every number traced to your data")
        take.pause(3.0)

        duration = take.now()
        video = page.video.path()
        context.close()
        browser.close()
    return Path(video), duration, take.fast


def encode(raw, duration, fast):
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    real = OUT / "showcase-realtime.mp4"
    subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", str(raw), "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-crf", "20", "-preset", "medium", "-movflags", "+faststart", str(real)], check=True)
    # Cut into normal and sped-up pieces, then join them.
    pieces, at = [], 0.0
    for start, end in fast:
        if start > at:
            pieces.append((at, start, 1.0))
        pieces.append((start, end, SPEEDUP))
        at = end
    pieces.append((at, duration + 5, 1.0))
    parts = [f"[0:v]trim={a:.3f}:{b:.3f},setpts=(PTS-STARTPTS)/{s}[v{i}]" for i, (a, b, s) in enumerate(pieces)]
    graph = ";".join(parts) + ";" + "".join(f"[v{i}]" for i in range(len(pieces))) + \
        f"concat=n={len(pieces)}:v=1:a=0,fps=30[out]"
    short = OUT / "showcase.mp4"
    subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", str(raw), "-filter_complex", graph, "-map", "[out]",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", "-preset", "medium",
                    "-movflags", "+faststart", str(short)], check=True)
    return real, short


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    base = sys.argv[3] if len(sys.argv) > 3 else "http://localhost:8000"
    raw, duration, fast = record(sys.argv[1], sys.argv[2], base)
    real, short = encode(raw, duration, fast)
    saved = sum(b - a for a, b in fast) * (1 - 1 / SPEEDUP)
    print(f"real time: {real} ({duration:.0f}s)")
    print(f"showcase:  {short} (about {duration - saved:.0f}s, {len(fast)} model waits sped up {SPEEDUP:g}x)")
