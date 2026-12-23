#!/usr/bin/env python3
"""
IsraeliCharts — Instagram REEL Poster (Graph API)
Publishes output/reel.mp4 as a Reel, with a track from Instagram's Audio API.

Usage: python post_reel.py [--check]
  --check   do everything except publish: finds a track, uploads the video and
            waits for Instagram to accept it. Unpublished uploads expire by
            themselves after 24 hours.

Env vars:
  IG_USER_ID, IG_ACCESS_TOKEN
  REEL_MUSIC_QUERY — optional search words for the music (default: "retro")
"""
import json, os, subprocess, sys
import urllib.error, urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

from post_carousel import GRAPH, GraphAPIError, api, publish_carousel, wait_finished

OUTDIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "output")


def video_ms(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", path], check=True, capture_output=True, text=True)
    return float(out.stdout) * 1000


def find_tracks(ig_user, token, query, min_ms):
    """Tracks long enough for the video. An empty query returns trending music."""
    params = {"audio_type": "music", "user_id": ig_user, "access_token": token}
    if query:
        params["search_query"] = query
    found = api("ig_audio", params, "GET")
    tracks = found.get("audio") or found.get("data") or []
    return [t for t in tracks if t.get("audio_id") and (t.get("duration_in_ms") or 0) >= min_ms]


def pick_track(ig_user, token, min_ms, day):
    """A different track each day, falling back to trending if the search is empty."""
    query = os.environ.get("REEL_MUSIC_QUERY") or "retro"
    for q in (query, None):
        tracks = find_tracks(ig_user, token, q, min_ms)
        print(f"  🎧 {len(tracks)} usable tracks for {q or 'trending'!r}")
        if tracks:
            return tracks[day.toordinal() % len(tracks)]
    sys.exit("❌ Instagram returned no usable music — not posting a silent Reel.")


def reel_caption(caption):
    return caption.replace("Swipe to find out! 👉", "Watch to find out! 👀")


def upload(container, token, path):
    """Send the file straight to Instagram, so the video needs no public URL."""
    url = container.get("uri") or \
        f"https://rupload.facebook.com/ig-api-upload/{GRAPH.rsplit('/', 1)[1]}/{container['id']}"
    with open(path, "rb") as f:
        data = f.read()
    req = urllib.request.Request(url, data=data, method="POST", headers={
        "Authorization": f"OAuth {token}", "offset": "0", "file_size": str(len(data)),
        "Content-Type": "application/octet-stream"})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            result = json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        raise GraphAPIError(f"Video upload -> HTTP {e.code}: "
                            f"{e.read().decode('utf-8', 'replace')}", http_status=e.code) from None
    if not result.get("success"):
        raise GraphAPIError(f"Video upload was not accepted: {result}")


def main(check=False):
    ig_user = os.environ["IG_USER_ID"]
    token   = os.environ["IG_ACCESS_TOKEN"]
    video   = os.path.join(OUTDIR, "reel.mp4")
    with open(os.path.join(OUTDIR, "caption.txt"), encoding="utf-8") as f:
        caption = reel_caption(f.read())

    track = pick_track(ig_user, token, video_ms(video), datetime.now(ZoneInfo("Asia/Jerusalem")))
    print(f"  🎵 {track.get('title')} — {track.get('display_artist')} ({track['audio_id']})")

    container = api(f"{ig_user}/media", {
        "media_type": "REELS",
        "upload_type": "resumable",
        "caption": caption,
        "audio_configuration": json.dumps({"audio_id": track["audio_id"], "audio_volume": 100}),
        "access_token": token,
    })
    print(f"  ✅ reel container: {container['id']}")
    upload(container, token, video)
    if not wait_finished(container["id"], token, tries=100):
        sys.exit(f"❌ Reel container {container['id']} never reached FINISHED — not publishing.")

    if check:
        print("✅ Check passed: Instagram accepted the video and the music. Nothing was published.")
        return
    media_id = publish_carousel(ig_user, container["id"], token)
    print(f"🎉 Reel published! Media ID: {media_id}")


if __name__ == "__main__":
    main(check="--check" in sys.argv[1:])
