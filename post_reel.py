#!/usr/bin/env python3
"""
IsraeliCharts — Instagram REEL Poster (Graph API)
Publishes output/reel.mp4 as a Reel, with a track from Instagram's Audio API.

Usage: python post_reel.py [--check | --songs]
  --check   do everything except publish: finds a track, uploads the video and
            waits for Instagram to accept it. Unpublished uploads expire by
            themselves after 24 hours.
  --songs   only list which of the coming week's #1s Instagram offers

Env vars:
  IG_USER_ID, IG_ACCESS_TOKEN
  REEL_MUSIC_QUERY — optional search words for the music (default: "retro")
"""
import json, os, re, subprocess, sys, unicodedata
import urllib.error, urllib.request
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from post_carousel import GRAPH, GraphAPIError, api, publish_carousel, wait_finished

OUTDIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "output")


def video_ms(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", path], check=True, capture_output=True, text=True)
    return float(out.stdout) * 1000


def words(text):
    """Comparable words: no accents, punctuation, brackets or '(Remastered)'."""
    text = re.sub(r"[\(\[].*?[\)\]]", " ", text or "")
    text = "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))
    return [w for w in re.sub(r"['’`]", "", text).replace("&", " and ").split() for w in re.findall(r"\w+", w)]


def is_song(track, title, artist):
    """Same title by the same artist, so covers and karaoke versions don't count."""
    skip = {"the", "and", "feat", "ft"}
    theirs = re.split(r"\s+-\s+", track.get("title") or "")[0]
    same_artist = (set(words(artist)) - skip) & set(words(track.get("display_artist")))
    return bool(words(title)) and words(theirs) == words(title) and bool(same_artist)


def find_song(ig_user, token, title, artist, min_ms, verbose=False):
    for query in (f"{title} {artist}", title):
        tracks = find_tracks(ig_user, token, query, min_ms)
        if verbose:
            print(f"     {query!r}: " + "; ".join(
                f"{t.get('title')} — {t.get('display_artist')}" for t in tracks[:4]))
        for t in tracks:
            if is_song(t, title, artist):
                return t
    return None


def find_tracks(ig_user, token, query, min_ms):
    """Tracks long enough for the video. An empty query returns trending music."""
    params = {"audio_type": "music", "user_id": ig_user, "access_token": token}
    if query:
        params["search_query"] = query
    found = api("ig_audio", params, "GET")
    tracks = found.get("audio") or found.get("data") or []
    return [t for t in tracks if t.get("audio_id") and (t.get("duration_in_ms") or 0) >= min_ms]


def listed_songs(caption):
    """The (title, artist) pairs the caption lists, in order."""
    return re.findall(r'^🏆 \d{4}: "(.+)" — (.+) \(\d+ years? ago', caption, re.M)


def pick_track(ig_user, token, min_ms, day, songs=()):
    """One of the day's own #1s if Instagram offers it (few are), otherwise a
    different royalty-free track each day, or trending if that search is empty."""
    for title, artist in songs:
        track = find_song(ig_user, token, title, artist, min_ms)
        if track:
            print(f"  🏆 using a song from the post: {title} — {artist}")
            return track
    print(f"  none of the {len(songs)} listed songs are offered")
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


def list_songs(days=7):
    """Report which upcoming #1s could be used as a Reel's music."""
    ig_user, token = os.environ["IG_USER_ID"], os.environ["IG_ACCESS_TOKEN"]
    with open(os.path.join(os.path.dirname(OUTDIR), "today_facts.json"), encoding="utf-8") as f:
        facts = json.load(f)
    today, found, total = datetime.now(ZoneInfo("Asia/Jerusalem")), 0, 0
    for n in range(days):
        md = (today + timedelta(days=n)).strftime("%m-%d")
        for fact in facts.get(md, []):
            title, artist = fact["n1"]["t"], fact["n1"]["a"]
            track = find_song(ig_user, token, title, artist, 20000, verbose=True)
            total, found = total + 1, found + bool(track)
            print(f"{'✅' if track else '—'} {md} {title} — {artist}")
    print(f"{found} of {total} songs available")


def main(check=False):
    ig_user = os.environ["IG_USER_ID"]
    token   = os.environ["IG_ACCESS_TOKEN"]
    video   = os.path.join(OUTDIR, "reel.mp4")
    with open(os.path.join(OUTDIR, "caption.txt"), encoding="utf-8") as f:
        caption = reel_caption(f.read())

    track = pick_track(ig_user, token, video_ms(video), datetime.now(ZoneInfo("Asia/Jerusalem")),
                       listed_songs(caption))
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
    if "--songs" in sys.argv[1:]:
        list_songs()
    else:
        main(check="--check" in sys.argv[1:])
