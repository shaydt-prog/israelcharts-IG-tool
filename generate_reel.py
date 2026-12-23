#!/usr/bin/env python3
"""
IsraeliCharts — Daily Instagram REEL Generator
Turns whatever slides are in output/ into a vertical 1080x1920 video, so any
change to the slide design carries over by itself. The video is silent: the
music is attached by Instagram at publish time (see post_reel.py).

Run after generate_carousel.py. Needs ffmpeg.
Outputs: output/reel.mp4 (not committed)
"""
import glob, os, subprocess, sys, tempfile
from PIL import Image, ImageEnhance, ImageFilter

W, H = 1080, 1920
# Instagram draws its caption and buttons over the bottom of a Reel, so slides
# sit above centre to keep their footer readable.
BOTTOM_CLEAR = 370
FIRST_SECONDS, SLIDE_SECONDS, FADE_SECONDS = 3.0, 3.5, 0.4
FPS = 30
OUTDIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "output")


def slide_paths(outdir=OUTDIR):
    slides = sorted(glob.glob(os.path.join(outdir, "slide_*.jpg")),
                    key=lambda p: int(p.split("_")[-1].split(".")[0]))
    # The carousel's first slide says "swipe", which makes no sense in a video.
    cover = os.path.join(outdir, "reel_cover.jpg")
    if slides and os.path.exists(cover):
        slides[0] = cover
    return slides


def make_frame(path):
    """Fit a slide of any size on a 9:16 frame, over a blurred copy of itself."""
    slide = Image.open(path).convert("RGB")
    scale = max(W / slide.width, H / slide.height) / 4
    bg = slide.resize((round(slide.width * scale) + 1, round(slide.height * scale) + 1))
    left, top = (bg.width - W // 4) // 2, (bg.height - H // 4) // 2
    bg = bg.crop((left, top, left + W // 4, top + H // 4)).filter(ImageFilter.GaussianBlur(14))
    frame = ImageEnhance.Brightness(bg.resize((W, H))).enhance(0.45)

    scale = min(W / slide.width, H / slide.height)
    slide = slide.resize((round(slide.width * scale), round(slide.height * scale)), Image.LANCZOS)
    free = H - slide.height
    y = max(free // 2, 0) if free < BOTTOM_CLEAR else free - BOTTOM_CLEAR
    frame.paste(slide, ((W - slide.width) // 2, y))
    return frame


def generate(outdir=OUTDIR):
    slides = slide_paths(outdir)
    if not slides:
        sys.exit("❌ No slides in output/ — run generate_carousel.py first.")
    out = os.path.join(outdir, "reel.mp4")

    with tempfile.TemporaryDirectory() as tmp:
        cmd, filters = ["ffmpeg", "-y", "-v", "error"], []
        last, start = "0:v", 0.0
        for i, path in enumerate(slides):
            frame = os.path.join(tmp, f"{i}.png")
            make_frame(path).save(frame)
            shown = FIRST_SECONDS if i == 0 else SLIDE_SECONDS
            # Each clip runs on for the length of the fade into the next one.
            cmd += ["-loop", "1", "-framerate", str(FPS), "-t", str(shown + FADE_SECONDS), "-i", frame]
            if i:
                filters.append(f"[{last}][{i}:v]xfade=transition=slideleft:"
                               f"duration={FADE_SECONDS}:offset={start:.2f}[v{i}]")
                last = f"v{i}"
            start += shown
        filters.append(f"[{last}]format=yuv420p[out]")
        cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
                "-filter_complex", ";".join(filters), "-map", "[out]", "-map", f"{len(slides)}:a",
                "-t", f"{start:.2f}", "-r", str(FPS),
                "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-flags", "+cgop",
                "-c:a", "aac", "-b:a", "128k",
                "-use_editlist", "0", "-movflags", "+faststart", out]
        subprocess.run(cmd, check=True)

    print(f"✅ reel.mp4 — {len(slides)} slides, {start:.1f}s")
    return out


if __name__ == "__main__":
    generate()
