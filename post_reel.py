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
  GH_TOKEN, GITHUB_REPOSITORY — to host the video while Instagram fetches it
"""
import json, os, re, subprocess, sys, time, unicodedata
import urllib.request
from contextlib import contextmanager
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import generate_reel
from generate_carousel import pick_facts
from post_carousel import GraphAPIError, api, publish_carousel, wait_finished

OUTDIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "output")


def words(text):
    """Comparable words: no accents, punctuation, brackets or '(Remastered)'."""
    text = re.sub(r"[\(\[].*?[\)\]]", " ", text or "")
    text = "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))
    return [w for w in re.sub(r"['’`]", "", text).replace("&", " and ").split() for w in re.findall(r"\w+", w)]


def plain(title):
    """The whole title, brackets included, as comparable words."""
    return words(re.sub(r"[()\[\]]", " ", title))


def is_song(track, title, artist):
    """Same title by the same artist, so covers and karaoke versions don't count."""
    skip = {"the", "and", "feat", "ft"}
    theirs = re.split(r"\s+-\s+", track.get("title") or "")[0]
    same_artist = (set(words(artist)) - skip) & set(words(track.get("display_artist")))
    return bool(words(title)) and words(theirs) == words(title) and bool(same_artist)


def find_song(ig_user, token, title, artist, min_ms):
    """The song's track, preferring the original over versions with something
    added to the title, such as "(Magical Christmas Mix)"."""
    other_version = None
    for query in (f"{title} {artist}", title):
        for track in find_tracks(ig_user, token, query, min_ms):
            if is_song(track, title, artist):
                if plain(track["title"]) == plain(title):
                    return track
                other_version = other_version or track
    return other_version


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


@contextmanager
def public_url(video):
    """Host the video while Instagram fetches it, as a temporary release of this
    public repository. Sending the file straight to Instagram's upload server
    needs no hosting, but in December 2026 it refused about half of all uploads."""
    tag = f"reel-upload-{int(time.time() * 1000)}"
    subprocess.run(["gh", "release", "create", tag, video, "--prerelease", "--title", tag,
                    "--notes", "Temporary video for Instagram. Removed automatically."], check=True)
    try:
        link = f"https://github.com/{os.environ['GITHUB_REPOSITORY']}/releases/download/{tag}/{os.path.basename(video)}"
        # Follow GitHub's redirect here, so Instagram gets the file's own address
        with urllib.request.urlopen(link, timeout=60) as response:
            yield response.geturl()
    finally:
        subprocess.run(["gh", "release", "delete", tag, "--cleanup-tag", "--yes"])


def create_reel(ig_user, token, video, caption, track, attempts=3):
    """Hand the Reel to Instagram and return its container, ready to publish.
    Nothing is posted yet, so a retry can't cause a duplicate."""
    for attempt in range(1, attempts + 1):
        try:
            with public_url(video) as url:
                container = api(f"{ig_user}/media", {
                    "media_type": "REELS",
                    "video_url": url,
                    "caption": caption,
                    "audio_configuration": json.dumps({"audio_id": track["audio_id"], "audio_volume": 100}),
                    "thumb_offset": generate_reel.COVER_MS,
                    "access_token": token,
                })
                print(f"  ✅ reel container: {container['id']}")
                if wait_finished(container["id"], token, tries=100):
                    return container["id"]
            problem = "Instagram could not process the video"
        except GraphAPIError as e:
            if e.code == 4:  # rate limited: retrying only burns more quota
                raise
            problem = e
        print(f"  ⚠️  attempt {attempt}/{attempts} failed: {problem}")
        if attempt < attempts:
            time.sleep(15 * attempt)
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
    container = create_reel(ig_user, token, video, caption, track)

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
