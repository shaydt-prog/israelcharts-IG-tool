#!/usr/bin/env python3
"""
IsraeliCharts — Instagram REEL Poster (Graph API)
Posts an animated Reel of the day's #1s, with one of those songs as its music.
Instagram offers few of the original songs to apps, so on most days there is
no match and no Reel.

Usage: python post_reel.py [--check [MM-DD] | --songs]
  --check   do everything except publish: finds a track (any track, if none of
            the day's songs is offered), uploads the video and waits for
            Instagram to accept it. Unpublished uploads expire by themselves
            after 24 hours.
  --songs   only list which of the coming week's #1s Instagram offers

Env vars:
  IG_USER_ID, IG_ACCESS_TOKEN
"""
import json, os, re, sys, time, unicodedata
import urllib.error, urllib.request
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import generate_reel
from generate_carousel import pick_facts
from post_carousel import GRAPH, GraphAPIError, api, publish_carousel, wait_finished

OUTDIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "output")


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


def find_song(ig_user, token, title, artist, min_ms):
    for query in (f"{title} {artist}", title):
        for track in find_tracks(ig_user, token, query, min_ms):
            if is_song(track, title, artist):
                return track
    return None


def find_tracks(ig_user, token, query, min_ms):
    """Tracks long enough for the video. An empty query returns trending music."""
    params = {"audio_type": "music", "user_id": ig_user, "access_token": token}
    if query:
        params["search_query"] = query
    found = api("ig_audio", params, "GET")
    tracks = found.get("audio") or found.get("data") or []
    return [t for t in tracks if t.get("audio_id") and (t.get("duration_in_ms") or 0) >= min_ms]


def pick_track(ig_user, token, facts, min_ms):
    """The first of the day's #1s that Instagram offers, or None."""
    for fact in facts:
        title, artist = fact["n1"]["t"], fact["n1"]["a"]
        track = find_song(ig_user, token, title, artist, min_ms)
        print(f"  {'✅' if track else '—'} {title} — {artist}")
        if track:
            return track
    return None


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


def upload_reel(ig_user, token, video, caption, track, attempts=3):
    """Upload the Reel and return its container, ready to publish. Instagram
    sometimes fails to process a good file, so start over with a new container.
    Nothing is public yet, so a retry can't cause a duplicate post."""
    for attempt in range(1, attempts + 1):
        try:
            container = api(f"{ig_user}/media", {
                "media_type": "REELS",
                "upload_type": "resumable",
                "caption": caption,
                "audio_configuration": json.dumps({"audio_id": track["audio_id"], "audio_volume": 100}),
                "thumb_offset": generate_reel.COVER_MS,
                "access_token": token,
            })
            print(f"  ✅ reel container: {container['id']}")
            upload(container, token, video)
            if wait_finished(container["id"], token, tries=100):
                return container["id"]
            problem = "Instagram could not process the video"
        except GraphAPIError as e:
            if e.code == 4:  # rate limited: retrying only burns more quota
                raise
            problem = e
        print(f"  ⚠️  upload attempt {attempt}/{attempts} failed: {problem}")
        if attempt < attempts:
            time.sleep(20 * attempt)
    sys.exit("❌ Instagram did not accept the Reel — not publishing.")


def list_songs(days=7):
    """Report which upcoming #1s could be used as a Reel's music."""
    ig_user, token = os.environ["IG_USER_ID"], os.environ["IG_ACCESS_TOKEN"]
    today = datetime.now(ZoneInfo("Asia/Jerusalem"))
    for n in range(days):
        facts, md_label = pick_facts((today + timedelta(days=n)).strftime("%m-%d"))
        print(md_label)
        track = pick_track(ig_user, token, facts, generate_reel.length_ms(facts))
        print("  → Reel" if track else "  → no Reel")


def main(check=False, md=None):
    ig_user = os.environ["IG_USER_ID"]
    token   = os.environ["IG_ACCESS_TOKEN"]
    facts, _ = pick_facts(md)
    min_ms = generate_reel.length_ms(facts)

    track = pick_track(ig_user, token, facts, min_ms)
    if not track and check:
        print("  none of the day's songs is offered; testing with another track")
        track = next(iter(find_tracks(ig_user, token, None, min_ms)), None)
    if not track:
        print("⏭️  Instagram offers none of the day's songs — no Reel today.")
        return
    print(f"  🎵 {track.get('title')} — {track.get('display_artist')} ({track['audio_id']})")

    video = generate_reel.generate(md)
    with open(os.path.join(OUTDIR, "caption.txt"), encoding="utf-8") as f:
        caption = reel_caption(f.read())
    container = upload_reel(ig_user, token, video, caption, track)

    if check:
        print("✅ Check passed: Instagram accepted the video and the music. Nothing was published.")
        return
    media_id = publish_carousel(ig_user, container, token)
    print(f"🎉 Reel published! Media ID: {media_id}")


if __name__ == "__main__":
    if "--songs" in sys.argv[1:]:
        list_songs()
    elif "--check" in sys.argv[1:]:
        # Only a check can use another date, so a Reel is always about today
        main(check=True, md=next((a for a in sys.argv[1:] if a[0] != "-"), None))
    else:
        main()
