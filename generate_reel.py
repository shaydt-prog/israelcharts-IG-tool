#!/usr/bin/env python3
"""
IsraeliCharts — Daily Instagram REEL Generator
An animated 1080x1920 version of the day's carousel, drawn with the same fonts,
colors and cards as generate_carousel.py. The video is silent: the music is
attached by Instagram at publish time (see post_reel.py).

Usage: python generate_reel.py [MM-DD]     (needs ffmpeg)
Outputs: output/reel.mp4 (not committed)
"""
import math, os, subprocess, sys
from multiprocessing import get_context
from PIL import Image, ImageColor, ImageDraw

import generate_carousel as gc
from generate_carousel import (BLUE, GREEN, INK, LEFT, PINK, SCALE, SKY, SOFT, WHITE, YELLOW,
                               draw_text, fit_lines, make_card, text_width)

W, H, FPS = 1080, 1920, 30
# Instagram covers the top and bottom of a Reel, and the right edge of its
# lower half. The slide layout starts TOP lower and its text is kept narrower.
TOP, COLUMN = 215, 800
# Keep the total under 20 seconds: since late 2026 Instagram's upload server
# rejects many longer videos with "Request processing failed".
COVER_SECONDS, FACT_SECONDS, SWEEP_SECONDS = 3.0, 3.2, 0.6
ART = 590
COVER_MS = 2800  # the moment used as the Reel's still image: the finished cover
ACCENTS = [YELLOW, PINK, GREEN, SKY]
OUTPUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "output", "reel.mp4")


# ── Motion ──────────────────────────────────────────────────
def progress(t, start, length):
    return min(max((t - start) / length, 0), 1)

def ease(p):
    """Fast start, soft landing."""
    return 1 - (1 - p) ** 4

def pop(p):
    """Overshoots a little, then settles."""
    return 1 + 2.4 * (p - 1) ** 3 + 1.4 * (p - 1) ** 2


# ── Layers: drawn once, then moved on every frame ───────────
def shrink(layer):
    return layer.resize((layer.width // SCALE, layer.height // SCALE), Image.Resampling.LANCZOS)

def text_layer(text, size, color, heading=False, bold=True):
    """One line of text, with its baseline at 1.1 x size from the top."""
    layer = Image.new("RGBA", (math.ceil(text_width(text, size, heading, bold) + 20) * SCALE,
                               math.ceil(size * 1.5) * SCALE), ImageColor.getrgb(color) + (0,))
    draw_text(ImageDraw.Draw(layer), 8, 1.1 * size, text, size, color, heading, bold)
    return shrink(layer)

def card_layer(w, h, radius, color, paint):
    return shrink(make_card(w, h, radius, color, paint))

def put(frame, layer, cx, cy, scale=1.0, angle=0.0, alpha=1.0):
    """Draw a layer centred on (cx, cy), with sub-pixel precision so slow
    movement stays smooth."""
    if alpha <= 0 or scale <= 0.01:
        return
    a = math.radians(angle)
    cos, sin = math.cos(a), math.sin(a)
    hw = (abs(layer.width * cos) + abs(layer.height * sin)) * scale / 2 + 2
    hh = (abs(layer.width * sin) + abs(layer.height * cos)) * scale / 2 + 2
    x0, y0 = max(math.floor(cx - hw), 0), max(math.floor(cy - hh), 0)
    x1, y1 = min(math.ceil(cx + hw), W), min(math.ceil(cy + hh), H)
    if x1 <= x0 or y1 <= y0:
        return
    c, s, dx, dy = cos / scale, sin / scale, x0 - cx, y0 - cy
    moved = layer.transform((x1 - x0, y1 - y0), Image.Transform.AFFINE,
                            (c, s, c * dx + s * dy + layer.width / 2,
                             -s, c, -s * dx + c * dy + layer.height / 2),
                            Image.Resampling.BICUBIC)
    mask = moved.getchannel("A")
    if alpha < 1:
        mask = mask.point(lambda v: round(v * alpha))
    frame.paste(moved.convert("RGB"), (x0, y0), mask)

def put_text(frame, layer, x, baseline, size, p, rise=70):
    """Text that slides up into place while it fades in."""
    put(frame, layer, x - 8 + layer.width / 2,
        baseline - 1.1 * size + layer.height / 2 + rise * (1 - ease(p)), alpha=min(p * 2.5, 1))

def background():
    """The slides' blue border and navy card, at full Reel height."""
    img = Image.new("RGB", (W * SCALE, H * SCALE), BLUE)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([36 * SCALE, 36 * SCALE, (W - 52) * SCALE, (H - 52) * SCALE],
                        radius=56 * SCALE, fill=INK)
    draw_text(d, LEFT, 139 + TOP, "Israeli", 44, WHITE, heading=True)
    draw_text(d, LEFT + text_width("Israeli ", 44, True), 139 + TOP, "Charts", 44, YELLOW, heading=True)
    return img.resize((W, H), Image.Resampling.LANCZOS)


# ── Scenes ──────────────────────────────────────────────────
class Cover:
    seconds = COVER_SECONDS

    def __init__(self, base, facts, md_label):
        self.base = base.copy()
        handle = text_layer(gc.HANDLE, 32, WHITE)
        put(self.base, handle, W - 108 - handle.width / 2, 135 + TOP - 11)

        lines = ["What was", "#1 in Israel", f"on {md_label}?"]
        size = 150
        if text_width(lines[2], size, True) > COLUMN + 60:
            month, day = md_label.split()
            lines[2:] = [f"on {month}", f"{day}?"]
            size = 132
        while max(text_width(line, size, True) for line in lines) > COLUMN + 60:
            size -= 2
        self.size, self.step = size, 552 // len(lines)
        self.lines = [text_layer(line, size, YELLOW if i == 1 else WHITE, True)
                      for i, line in enumerate(lines)]

        self.cards = []
        for i, fact in enumerate(facts):
            def paint(c, x, y, label=str(fact["year"])):
                draw_text(c, x + (276 - text_width(label, 76, True)) / 2, y + 92, label, 76, INK, True)
            self.cards.append(card_layer(276, 132, 24, ACCENTS[i % 4], paint))
        n = len(facts)
        self.guess = text_layer(f"Guess {gc.NUMBER_WORDS[n]}" if n > 1 else "Can you guess it?", 40, WHITE)

    def draw(self, t):
        frame = self.base.copy()
        for i, line in enumerate(self.lines):
            # Starts slightly under way, so the very first frame isn't empty
            put_text(frame, line, LEFT, 205 + TOP + round(0.846 * self.size) + i * self.step,
                     self.size, progress(t, i * 0.14 - 0.15, 0.6))
        for i, card in enumerate(self.cards):
            p = progress(t, 0.75 + i * 0.13, 0.5)
            tilt = [-1.6, 1.2, -1, 1.4, -1.2][i]
            sway = 1.3 * math.sin(2.6 * t + i * 1.3)
            put(frame, card, LEFT + 138 + i % 3 * 298, 881 + TOP + i // 3 * 155 + 90 * (1 - ease(p)),
                pop(p), tilt + sway + 14 * (1 - ease(p)), min(p * 3, 1))
        put_text(frame, self.guess, LEFT, gc.LAST_BASELINE + TOP, 40, progress(t, 1.7, 0.5), rise=30)
        return frame


class Fact:
    seconds = FACT_SECONDS

    def __init__(self, base, fact, number, total):
        self.base, self.number, self.total, self.fact = base, number, total, fact
        n1 = fact["n1"]
        art = Image.new("RGB", (ART * SCALE, ART * SCALE), INK)
        gc.paste_art(art, gc.get_artwork(n1["a"], n1["t"]), 0, 0, ART)
        self.art = art
        mask = Image.new("L", art.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, art.width - 1, art.height - 1], radius=32 * SCALE, fill=255)
        self.mask = mask.resize((ART, ART), Image.Resampling.LANCZOS)

        when = "Years ago this week" if fact.get("approx") else "Years ago today"
        self.year = self.stat(YELLOW, fact["year"], "Year")
        self.songs = self.stat(GREEN, fact["total"], "Songs on the chart")
        # The "years ago" card counts up, so it needs one layer per number shown
        self.ago = [self.stat(PINK, n, when) for n in range(fact["ago"] + 1)]

        artist_size, artist = fit_lines(n1["a"], COLUMN, 1, range(50, 38, -2))
        if len(artist) > 1:
            artist_size, artist = fit_lines(n1["a"], COLUMN, 2, range(38, 26, -2))
        size, title = fit_lines(n1["t"], COLUMN, 3, range(116, 40, -2),
                                max_h=235 if len(artist) == 1 else 205, heading=True)
        y, self.text = 850 + TOP, []
        for line in title:
            self.text.append((text_layer(line, size, YELLOW, True), y + round(0.846 * size), size))
            y += size
        for i, line in enumerate(artist):
            self.text.append((text_layer(line, artist_size, WHITE),
                              y + 20 + round(artist_size * (1.014 + 1.2 * i)), artist_size))
        self.text.append((text_layer("#1 on the Israeli chart", 34, SOFT, bold=False),
                          gc.LAST_BASELINE + TOP, 34))

    @staticmethod
    def stat(color, number, label):
        def paint(c, x, y):
            draw_text(c, x + 30, y + 91, str(number), 84, INK, heading=True)
            draw_text(c, x + 30, y + 136, label, 28, INK)
        return card_layer(350, 164, 26, color, paint)

    def count(self, p):
        return round(self.fact["ago"] * ease(p))

    def progress_bar(self, frame, t):
        """The slides' progress dots, with the current one filling up."""
        w, h = 34 * self.total + 40, 24
        bar = Image.new("RGB", (w * SCALE, h * SCALE), INK)
        d = ImageDraw.Draw(bar)
        x = 0
        for i in range(1, self.total + 1):
            width = 56 if i == self.number else 20
            box = [x * SCALE, 2 * SCALE, (x + width) * SCALE, 22 * SCALE]
            d.rounded_rectangle(box, radius=10 * SCALE, outline=WHITE, width=4 * SCALE,
                                fill=WHITE if i < self.number else None)
            if i == self.number:
                box[2] = (x + 20 + 36 * progress(t, 0, self.seconds)) * SCALE
                d.rounded_rectangle(box, radius=10 * SCALE, fill=WHITE)
            x += width + 14
        x -= 14
        bar = bar.resize((w, h), Image.Resampling.LANCZOS)
        frame.paste(bar, (W - 108 - x, 112 + TOP))

    def draw(self, t):
        frame = self.base.copy()
        self.progress_bar(frame, t)

        # Cover art swings in, then keeps zooming slowly
        p = progress(t, 0.1, 0.65)
        inset = self.art.width * 0.045 * progress(t, 0, self.seconds + SWEEP_SECONDS)
        art = self.art.resize((ART, ART), Image.Resampling.BICUBIC,
                              (inset, inset, self.art.width - inset, self.art.height - inset))
        art.putalpha(self.mask)
        put(frame, art, LEFT + ART / 2 - 260 * (1 - ease(p)), 200 + ART / 2 + TOP,
            0.72 + 0.28 * pop(p), -9 * (1 - ease(p)), min(p * 3, 1))

        # Stat cards pop in from the right, one after the other
        counted = self.count(progress(t, 0.65, 1.0))
        for i, (card, tilt) in enumerate([(self.year, -1.6), (self.ago[counted], 1.3), (self.songs, -1.3)]):
            p = progress(t, 0.42 + i * 0.16, 0.5)
            sway = 0.9 * math.sin(2.4 * t + i * 1.7)
            put(frame, card, 815 + 220 * (1 - ease(p)), 304 + TOP + i * 186,
                pop(p), tilt + sway + 12 * (1 - ease(p)), min(p * 3, 1))

        for i, (layer, baseline, size) in enumerate(self.text):
            put_text(frame, layer, LEFT, baseline, size, progress(t, 0.65 + i * 0.13, 0.55))
        return frame


# ── Timeline ────────────────────────────────────────────────
def sweep(old, new, p, color, second, backwards):
    """Two tilted color bands sweep across and leave the next scene behind."""
    p = p * p * (3 - 2 * p)
    lean, band = 260, 210
    x = -2 * band - lean + p * (W + 2 * band + 2 * lean)

    def area(left, right):
        points = [(left + lean, 0), (right + lean, 0), (right, H), (left, H)]
        return [(W - px, py) for px, py in points] if backwards else points

    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).polygon(area(-3 * W, x), fill=255)
    frame = Image.composite(new, old, mask)
    d = ImageDraw.Draw(frame)
    d.polygon(area(x, x + band), fill=color)
    d.polygon(area(x + band, x + 2 * band), fill=second)
    return frame

_scenes = []

def render(n):
    t = n / FPS
    for i, scene in enumerate(_scenes):
        if t < scene.seconds or i == len(_scenes) - 1:
            break
        t -= scene.seconds
    frame = scene.draw(t)
    # The sweep starts with each new scene, over the end of the one before
    if i and t < SWEEP_SECONDS:
        before = _scenes[i - 1]
        frame = sweep(before.draw(before.seconds + t), frame, t / SWEEP_SECONDS,
                      ACCENTS[(i - 1) % 4], ACCENTS[i % 4], backwards=i % 2 == 0)
    return frame.tobytes()

def length_ms(facts):
    return round((COVER_SECONDS + FACT_SECONDS * len(facts)) * 1000)

def generate(md=None):
    facts, md_label = gc.pick_facts(md)
    base = background()
    _scenes[:] = [Cover(base, facts, md_label)] + \
                 [Fact(base, fact, i + 1, len(facts)) for i, fact in enumerate(facts)]
    seconds = sum(scene.seconds for scene in _scenes)
    frames = round(seconds * FPS)

    os.makedirs(os.path.dirname(OUTPUT), exist_ok=True)
    ffmpeg = subprocess.Popen(
        ["ffmpeg", "-y", "-v", "error",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
         "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", f"{frames / FPS:.3f}",
         "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
         "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
         "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-flags", "+cgop",
         "-c:a", "aac", "-b:a", "128k", "-use_editlist", "0", "-movflags", "+faststart", OUTPUT],
        stdin=subprocess.PIPE)
    # "fork" hands the drawn layers to the workers without copying them
    with get_context("fork").Pool() as pool:
        for data in pool.imap(render, range(frames), chunksize=4):
            ffmpeg.stdin.write(data)
    ffmpeg.stdin.close()
    if ffmpeg.wait():
        sys.exit("❌ ffmpeg failed to encode the Reel.")
    print(f"✅ reel.mp4 — {len(facts)} songs, {seconds:.1f}s")
    return OUTPUT


if __name__ == "__main__":
    generate(sys.argv[1] if len(sys.argv) > 1 else None)
