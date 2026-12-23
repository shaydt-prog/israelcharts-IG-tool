#!/usr/bin/env python3
"""
IsraeliCharts — Daily Instagram CAROUSEL Generator
Slide 1: "Guess what was #1?" teaser
Slides 2-6: up to 5 facts, each with real album artwork (iTunes API)

Usage: python generate_carousel.py [MM-DD]
Outputs: output/slide_1.jpg ... slide_N.jpg + caption.txt
"""
import json, os, sys, io, re
import urllib.request, urllib.parse
from datetime import datetime, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo
from PIL import Image, ImageColor, ImageDraw, ImageFont, ImageOps

W, H = 1080, 1350
SCALE = 2  # draw at double size, then shrink, so tilted cards get smooth edges
HANDLE = "@israelmusiccharts"
SITE = "israelcharts.com"

# Same palette and fonts as israelcharts.com
INK, BLUE, WHITE, SOFT = "#0F1B3D", "#2F6BFF", "#FFFFFF", "#C9D2EA"
YELLOW, PINK, GREEN, SKY, RED = "#FFD23F", "#FF9CCB", "#BDF27A", "#CFE0FF", "#D4202C"

FONT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")
HEBREW = re.compile(r"[\u0590-\u05FF]")

LEFT = 92            # left edge of the text column
COLUMN = 880         # width of the text column
LAST_BASELINE = 1227 # baseline of the bottom line on every slide

@lru_cache(maxsize=None)
def font(size, heading=False, hebrew=False, bold=True):
    """Space Grotesk for headings, Inter for the rest, Rubik for Hebrew."""
    if hebrew:
        name, axes = "Rubik.ttf", [700 if heading else 600]
    elif heading:
        name, axes = "SpaceGrotesk.ttf", [700]
    else:
        name, axes = "Inter.ttf", [min(max(size, 14), 32), 600 if bold else 400]
    f = ImageFont.truetype(os.path.join(FONT_DIR, name), size * SCALE,
                           layout_engine=ImageFont.Layout.BASIC)
    f.set_variation_by_axes(axes)
    return f

def tracking(size, heading):
    """Extra space between letters, in final pixels. Headings are set tighter."""
    return -0.02 * size if heading else 0

def text_width(text, size, heading=False, bold=True):
    f = font(size, heading, bool(HEBREW.search(text)), bold)
    return f.getlength(text) / SCALE + tracking(size, heading) * len(text)

def draw_text(d, x, y, text, size, fill, heading=False, bold=True, right=False):
    """Draw one line with its baseline at y, starting (or ending) at x."""
    f = font(size, heading, bool(HEBREW.search(text)), bold)
    if right:
        x -= text_width(text, size, heading, bold)
    # The basic layout engine draws left to right. The archive's Hebrew names
    # hold no Latin letters or digits, so reversing them gives the right order.
    if HEBREW.search(text):
        text = text[::-1]
    for i, ch in enumerate(text):
        # Measure the pair, so kerning with the previous letter is kept.
        before = f.getlength(text[:i + 1]) - f.getlength(ch)
        d.text((x * SCALE + before + i * tracking(size, heading) * SCALE, y * SCALE),
               ch, font=f, fill=fill, anchor="ls")

def wrap_text(text, size, max_w, heading=False):
    lines, cur = [], ""
    for word in text.split():
        trial = f"{cur} {word}".strip()
        if cur and text_width(trial, size, heading) > max_w:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    return lines + [cur] if cur else lines

def fit_lines(text, max_w, max_lines, sizes, max_h=None, heading=False):
    """Largest size at which the text fits, with the lines it wraps into."""
    for size in sizes:
        lines = wrap_text(text, size, max_w, heading)
        if (len(lines) <= max_lines
                and all(text_width(line, size, heading) <= max_w for line in lines)
                and (max_h is None or len(lines) * size <= max_h)):
            break
    return size, lines

def paste_card(img, x, y, w, h, radius, color, angle, paint):
    """Paste a tilted rounded card. `paint` draws its contents, measured from
    the card's own top left corner."""
    pad = 20
    layer = Image.new("RGBA", ((w + 2 * pad) * SCALE, (h + 2 * pad) * SCALE),
                      ImageColor.getrgb(color) + (0,))
    d = ImageDraw.Draw(layer)
    d.rounded_rectangle([pad * SCALE, pad * SCALE, (pad + w) * SCALE, (pad + h) * SCALE],
                        radius=radius * SCALE, fill=color)
    paint(d, pad, pad)
    layer = layer.rotate(-angle, Image.Resampling.BICUBIC)
    img.paste(layer, ((x - pad) * SCALE, (y - pad) * SCALE), layer)

def billboard():
    """The website's homepage banner: a navy card on blue, with the logo."""
    img = Image.new("RGB", (W * SCALE, H * SCALE), BLUE)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([36 * SCALE, 36 * SCALE, (W - 52) * SCALE, (H - 52) * SCALE],
                        radius=56 * SCALE, fill=INK)
    draw_text(d, LEFT, 139, "Israeli", 44, WHITE, heading=True)
    draw_text(d, LEFT + text_width("Israeli ", 44, True), 139, "Charts", 44, YELLOW, heading=True)
    return img, d

def finish(img):
    return img.resize((W, H), Image.Resampling.LANCZOS)

# ── Album art fetch (iTunes API, no key needed) ─────────────
def clean_title(t):
    """Strip parentheticals for better search hits."""
    return re.sub(r'\s*[\(\[].*?[\)\]]', '', t).strip()

def get_artwork(artist, title):
    for query in (f"{artist} {title}", f"{artist} {clean_title(title)}", f"{clean_title(title)} {artist}"):
        try:
            q = urllib.parse.quote(query)
            url = f"https://itunes.apple.com/search?term={q}&entity=song&limit=1"
            with urllib.request.urlopen(url, timeout=10) as r:
                data = json.loads(r.read().decode())
            if data["resultCount"] > 0:
                art_url = data["results"][0]["artworkUrl100"].replace("100x100", "600x600")
                with urllib.request.urlopen(art_url, timeout=15) as r:
                    return Image.open(io.BytesIO(r.read())).convert("RGB")
        except Exception:
            continue
    return None

# ── Slide 1: Teaser ─────────────────────────────────────────
NUMBER_WORDS = {2: "both", 3: "all three", 4: "all four", 5: "all five"}

def make_teaser(md_label, years, swipe=True):
    """Cover slide. swipe=False leaves out the swipe prompt, for use in video."""
    img, d = billboard()
    draw_text(d, W - 108, 135, HANDLE, 32, WHITE, right=True)

    # Short dates fit on one line, in larger type. Long ones ("December 23")
    # drop the day to a fourth line. Both fill the same height.
    date = [f"on {md_label}?"]
    size = 168
    if text_width(date[0], size, True) > COLUMN:
        month, day = md_label.split()
        date = [f"on {month}", f"{day}?"]
        size = 138
        while text_width(date[0], size, True) > COLUMN:
            size -= 2
    headline = ["What was", "#1 in Israel"] + date
    step = 552 // len(headline)
    for i, line in enumerate(headline):
        draw_text(d, LEFT, 205 + round(0.846 * size) + i * step, line, size,
                  YELLOW if i == 1 else WHITE, heading=True)

    colors = [YELLOW, PINK, GREEN, SKY, YELLOW]
    angles = [-1.6, 1.2, -1, 1.4, -1.2]
    for i, year in enumerate(years):
        def paint(c, x, y, label=str(year)):
            draw_text(c, x + (276 - text_width(label, 76, True)) / 2, y + 92, label, 76, INK, heading=True)
        paste_card(img, LEFT + i % 3 * 298, 815 + i // 3 * 155, 276, 132, 24, colors[i], angles[i], paint)

    guess = f"Guess {NUMBER_WORDS[len(years)]}" if len(years) > 1 else "Can you guess it"
    if swipe:
        # Arrow in the first free spot after the year cards
        x, y = LEFT + len(years) % 3 * 298 + 36, 1036 if len(years) >= 3 else 881
        for line in ([(x, y), (x + 122, y)], [(x + 84, y - 37), (x + 122, y), (x + 84, y + 37)]):
            d.line([(px * SCALE, py * SCALE) for px, py in line], fill=WHITE, width=13 * SCALE, joint="curve")
            for px, py in line:
                d.ellipse([(px - 6.5) * SCALE, (py - 6.5) * SCALE, (px + 6.5) * SCALE, (py + 6.5) * SCALE], fill=WHITE)
        guess += ", then swipe" if len(years) > 1 else "? Swipe"
    else:
        guess += "?" if len(years) == 1 else ""
    draw_text(d, LEFT, LAST_BASELINE, guess, 40, WHITE)
    return finish(img)

# ── Fact slide with album art ───────────────────────────────
def paste_art(img, art, x, y, size):
    box = (size * SCALE, size * SCALE)
    mask = Image.new("L", box, 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, box[0] - 1, box[1] - 1], radius=32 * SCALE, fill=255)
    if art:
        art = ImageOps.fit(art, box, Image.Resampling.LANCZOS)
    else:
        # No artwork found: a record on a pale blue sleeve. It sits left of
        # centre because the stat cards cover the sleeve's right edge.
        art = Image.new("RGB", box, SKY)
        c = ImageDraw.Draw(art)
        cx, cy = 275, size // 2
        for r, color in [(235, INK), (200, "#2A3866"), (197, INK), (165, "#2A3866"), (162, INK),
                         (130, "#2A3866"), (127, INK), (88, RED), (13, SKY)]:
            c.ellipse([(cx - r) * SCALE, (cy - r) * SCALE, (cx + r) * SCALE, (cy + r) * SCALE], fill=color)
    img.paste(art, (x * SCALE, y * SCALE), mask)

def make_fact_slide(fact, slide_no, total):
    n1 = fact["n1"]
    img, d = billboard()

    # Progress dots, right-aligned, with the current slide drawn as a bar
    x = W - 108 - (total - 1) * 34 - 56
    for i in range(1, total + 1):
        w = 56 if i == slide_no else 20
        d.rounded_rectangle([x * SCALE, 114 * SCALE, (x + w) * SCALE, 134 * SCALE], radius=10 * SCALE,
                            fill=WHITE if i == slide_no else None, outline=WHITE, width=4 * SCALE)
        x += w + 14

    paste_art(img, get_artwork(n1["a"], n1["t"]), LEFT, 200, 590)

    when = "Years ago this week" if fact.get("approx") else "Years ago today"
    stats = [(YELLOW, fact["year"], "Year", -1.6),
             (PINK, fact["ago"], when, 1.3),
             (GREEN, fact["total"], "Songs on the chart", -1.3)]
    for i, (color, number, label, angle) in enumerate(stats):
        def paint(c, x, y, number=str(number), label=label):
            draw_text(c, x + 30, y + 91, number, 84, INK, heading=True)
            draw_text(c, x + 30, y + 136, label, 28, INK)
        paste_card(img, 640, 222 + i * 186, 350, 164, 26, color, angle, paint)

    # Song title: up to 3 lines within a fixed height, so the artist always fits
    y = 850
    artist_size, artist_lines = fit_lines(n1["a"], COLUMN, 1, range(50, 38, -2))
    if len(artist_lines) > 1:
        artist_size, artist_lines = fit_lines(n1["a"], COLUMN, 2, range(38, 26, -2))
    size, lines = fit_lines(n1["t"], COLUMN, 3, range(116, 40, -2),
                            max_h=235 if len(artist_lines) == 1 else 205, heading=True)
    for line in lines:
        draw_text(d, LEFT, y + round(0.846 * size), line, size, YELLOW, heading=True)
        y += size

    for i, line in enumerate(artist_lines):
        draw_text(d, LEFT, y + 20 + round(artist_size * (1.014 + 1.2 * i)), line, artist_size, WHITE)

    draw_text(d, LEFT, LAST_BASELINE, "#1 on the Israeli chart", 34, SOFT, bold=False)
    return finish(img)

# ── Main ────────────────────────────────────────────────────
def generate(md=None):
    tz = ZoneInfo("Asia/Jerusalem")
    now = datetime.now(tz)
    if md is None: md = now.strftime("%m-%d")

    with open(os.path.join(os.path.dirname(__file__), "today_facts.json"), encoding="utf-8") as f:
        TF = json.load(f)

    # Facts for the exact date. A missing or thin date is filled by the
    # padding block below, which borrows the same week's #1s. We keep `md`
    # (today's real date) for all labelling — charts were weekly, so a #1 from
    # a day or two away was still #1 on this date. Relabelling the post to the
    # borrowed neighbour instead made a missing day (e.g. 07-24) publish as a
    # verbatim duplicate of its neighbour ("July 23").
    facts = list(TF.get(md, []))

    # Pad thin dates from neighboring days: charts were weekly, so a #1
    # from a day or two away was still #1 on this date. Mark those facts
    # so slides say "this week" instead of "today".
    if len(facts) < 5:
        base_dt = datetime.strptime(f"2000-{md}", "%Y-%m-%d")  # leap year keeps 02-29 valid
        used_years = {f["year"] for f in facts}
        for off in (1, -1, 2, -2, 3, -3):
            if len(facts) >= 5: break
            key = (base_dt + timedelta(days=off)).strftime("%m-%d")
            for f in TF.get(key, []):
                if len(facts) >= 5: break
                if f["year"] in used_years: continue
                f = dict(f, approx=True)
                facts.append(f); used_years.add(f["year"])

    facts = sorted(facts, key=lambda f: -f["year"])[:5]   # up to 5, recent first
    if not facts:
        sys.exit(f"No chart data for {md} or the surrounding week — nothing to post.")
    try:
        md_label = datetime.strptime(f"2000-{md}", "%Y-%m-%d").strftime("%B %-d")
    except ValueError:
        md_label = datetime.strptime(f"2000-{md}", "%Y-%m-%d").strftime("%B %d").replace(" 0", " ")

    outdir = os.path.join(os.path.dirname(__file__), "output")
    os.makedirs(outdir, exist_ok=True)
    # Clean old slides
    for f_ in os.listdir(outdir):
        if f_.startswith("slide_"): os.remove(os.path.join(outdir, f_))

    paths = []

    # Slide 1: teaser
    years = [f["year"] for f in facts]
    teaser = make_teaser(md_label, years)
    p = os.path.join(outdir, "slide_1.jpg")
    teaser.save(p, "JPEG", quality=92); paths.append(p)
    print(f"✅ slide_1.jpg (teaser)")

    # Same cover without the swipe prompt, for the Reel
    make_teaser(md_label, years, swipe=False).save(
        os.path.join(outdir, "reel_cover.jpg"), "JPEG", quality=92)

    # Slides 2..N: facts with album art
    total = len(facts)
    for i, fact in enumerate(facts):
        slide = make_fact_slide(fact, i+1, total)
        p = os.path.join(outdir, f"slide_{i+2}.jpg")
        slide.save(p, "JPEG", quality=92); paths.append(p)
        art_status = "with art" 
        print(f"✅ slide_{i+2}.jpg — {fact['year']}: {fact['n1']['t'][:40]}")

    # Caption
    lines = [f"🎵 GUESS WHAT WAS #1 IN ISRAEL — {md_label}? Swipe to find out! 👉\n"]
    for fact in facts:
        n1 = fact["n1"]
        when = f"{fact['ago']} years ago" + (" this week" if fact.get("approx") else "")
        lines.append(f"🏆 {fact['year']}: \"{n1['t']}\" — {n1['a']} ({when})")
    lines.append(f"\n🔎 Explore the full archive: 1,548 weekly charts, 1961–1997 → {SITE}")
    lines.append("\n#IsraeliCharts #OnThisDay #MusicHistory #ChartHistory #Israel #מצעד #רשתגימל "
                 "#80smusic #90smusic #70smusic #retromusic #nostalgia #musicfacts #numberone #vinyl #popmusic")
    with open(os.path.join(outdir, "caption.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print(f"✅ caption.txt")
    return paths

if __name__ == "__main__":
    generate(sys.argv[1] if len(sys.argv) > 1 else None)
