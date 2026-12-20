#!/usr/bin/env python3
"""Your MyAnimeList queue for the Omarchy bar, as one JSON object.

Reads the public "watching" list (and airing shows you plan to watch) with a
MAL client ID, enriches it from AniList (covers, cover colors, airing times,
Crunchyroll links), orders it by mal-sync's Crunchyroll and Jellyfin
history when given, caches cover art locally, and notifies when a new episode
of something you watch comes out. `--increment ID` marks the next episode
watched, using an OAuth token from mal-sync when one is available.
"""

import argparse
import concurrent.futures
import configparser
import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

USER_AGENT = "omarchy-mal/0.1 (+https://github.com/tetraslam/omarchy-mal)"
MAL_API = "https://api.myanimelist.net/v2"
ANILIST_API = "https://graphql.anilist.co"
CACHE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "omarchy-mal"
MAL_SYNC = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "mal-sync"

ANILIST_QUERY = """
query ($ids: [Int]) {
  Page(perPage: 50) {
    media(idMal_in: $ids, type: ANIME) {
      idMal
      title { english romaji }
      episodes
      status
      nextAiringEpisode { episode airingAt }
      coverImage { large color }
      siteUrl
      externalLinks { site url }
    }
  }
}
"""


def http_json(url, data=None, headers=None, timeout=20, method=None):
    request = urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT, **(headers or {})}, method=method)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path, payload, private=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, separators=(",", ":"))
        os.chmod(name, 0o600 if private else 0o644)
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


# ------------------------------------------------------------------ credentials

def client_id(explicit):
    if explicit:
        return explicit
    if os.environ.get("MAL_CLIENT_ID"):
        return os.environ["MAL_CLIENT_ID"]
    return (read_json(MAL_SYNC / "config.json", {}) or {}).get("mal_client_id", "")


def access_token():
    """A user token from mal-sync's login, refreshed (and saved back) when stale."""
    token = read_json(MAL_SYNC / "mal-token.json")
    config = read_json(MAL_SYNC / "config.json", {}) or {}
    if not token or not token.get("access_token"):
        return ""
    if int(token.get("expires_at", 0)) > time.time():
        return token["access_token"]
    if not token.get("refresh_token") or not config.get("mal_client_id"):
        return ""
    body = urllib.parse.urlencode({
        "client_id": config["mal_client_id"],
        "client_secret": config.get("mal_client_secret", ""),
        "grant_type": "refresh_token",
        "refresh_token": token["refresh_token"],
    }).encode()
    fresh = http_json("https://myanimelist.net/v1/oauth2/token", data=body,
                      headers={"Content-Type": "application/x-www-form-urlencoded"})
    fresh.setdefault("refresh_token", token["refresh_token"])
    fresh["expires_at"] = int(time.time()) + int(fresh.get("expires_in", 3600)) - 60
    write_json(MAL_SYNC / "mal-token.json", fresh, private=True)
    return fresh["access_token"]


def can_write():
    token = read_json(MAL_SYNC / "mal-token.json") or {}
    return bool(token.get("refresh_token") or token.get("access_token"))


# ------------------------------------------------------------------ fetching

LIST_FIELDS = "list_status,num_episodes,status,alternative_titles,main_picture,broadcast"


def mal_list(username, cid, status):
    url = f"{MAL_API}/users/{urllib.parse.quote(username)}/animelist?" + urllib.parse.urlencode(
        {"status": status, "limit": 1000, "fields": LIST_FIELDS, "nsfw": "true", "sort": "list_updated_at"})
    items = []
    while url:
        payload = http_json(url, headers={"X-MAL-CLIENT-ID": cid})
        items.extend(payload.get("data", []))
        url = payload.get("paging", {}).get("next", "")
    return items


def anilist_media(ids):
    media = {}
    for start in range(0, len(ids), 50):
        chunk = ids[start:start + 50]
        body = json.dumps({"query": ANILIST_QUERY, "variables": {"ids": chunk}}).encode()
        payload = http_json(ANILIST_API, data=body, headers={"Content-Type": "application/json", "Accept": "application/json"})
        for item in payload["data"]["Page"]["media"] or []:
            if item.get("idMal"):
                media[int(item["idMal"])] = item
    return media


def cache_cover(mal_id, url):
    if not url:
        return ""
    path = CACHE / "covers" / f"{mal_id}{Path(urllib.parse.urlparse(url).path).suffix or '.jpg'}"
    if path.exists():
        return str(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=15) as response:
            data = response.read()
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, path)
        return str(path)
    except (OSError, urllib.error.URLError):
        return url


def crunchyroll_pwa():
    """The firefoxpwa site id of an installed Crunchyroll web app, if any."""
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "applications"
    for path in base.glob("FFPWA-*.desktop"):
        parser = configparser.ConfigParser(interpolation=None, strict=False)
        try:
            parser.read(path, encoding="utf-8")
            entry = parser["Desktop Entry"]
        except (configparser.Error, KeyError, OSError, UnicodeDecodeError):
            continue
        if entry.get("Name", "").strip().lower() == "crunchyroll":
            return path.stem.removeprefix("FFPWA-")
    return ""


# ------------------------------------------------------------------ shaping

def aired_count(media, total):
    status = (media or {}).get("status") or ""
    upcoming = (media or {}).get("nextAiringEpisode")
    if upcoming:
        return max(0, int(upcoming["episode"]) - 1)
    if status in ("FINISHED", "CANCELLED"):
        return total
    if status == "NOT_YET_RELEASED":
        return 0
    return total


def crunchyroll_url(media):
    for link in (media or {}).get("externalLinks") or []:
        if "crunchyroll" in str(link.get("site", "")).lower() and link.get("url"):
            return link["url"].replace("http://", "https://", 1)
    return ""


def shape(item, media, list_name):
    node = item["node"]
    status = item["list_status"]
    mal_id = int(node["id"])
    media = media or {}
    total = int(node.get("num_episodes") or media.get("episodes") or 0)
    watched = int(status.get("num_episodes_watched") or 0)
    aired = aired_count(media, total)
    english = (media.get("title") or {}).get("english") or (node.get("alternative_titles") or {}).get("en") or ""
    upcoming = media.get("nextAiringEpisode")
    return {
        "id": mal_id,
        "list": list_name,
        "title": english or node["title"],
        "romaji": node["title"],
        "color": (media.get("coverImage") or {}).get("color") or "",
        "cover": (media.get("coverImage") or {}).get("large") or (node.get("main_picture") or {}).get("medium") or "",
        "watched": watched,
        "total": total,
        "aired": aired,
        "behind": max(0, aired - watched) if list_name == "watching" else 0,
        "next": watched + 1 if not total or watched < total else 0,
        "updatedAt": status.get("updated_at") or "",
        "airing": {"episode": int(upcoming["episode"]), "at": int(upcoming["airingAt"])} if upcoming else None,
        "crunchyroll": crunchyroll_url(media),
        "jellyfin": "",
        "watchOn": "",
        "malUrl": f"https://myanimelist.net/anime/{mal_id}",
    }


def jellyfin_url():
    """mal-sync's Jellyfin server, for opening shows there."""
    url = os.environ.get("JELLYFIN_URL") or (read_json(MAL_SYNC / "config.json", {}) or {}).get("jellyfin_url", "")
    url = str(url or "").strip().rstrip("/")
    return url if url.startswith(("http://", "https://")) else ""


def watch_history(path, jellyfin=""):
    """mal-sync's review file: when and where each show was last watched.

    Entries are Crunchyroll or Jellyfin history (older files have no `source`
    and are all Crunchyroll). Excluded entries are skipped: mal-sync leaves an
    entry out when its match or progress is unconfirmed.
    """
    history = {}
    review = read_json(path, {}) if path else {}
    for show in (review or {}).get("shows", []):
        if not show.get("mal_id") or show.get("include") is False:
            continue
        source = str(show.get("source") or "crunchyroll")
        entry = history.setdefault(int(show["mal_id"]), {"at": "", "crunchyroll": "", "jellyfin": "", "source": ""})
        at = str(show.get("last_watched_at") or "")
        if at > entry["at"] or not entry["source"]:
            entry["source"] = source
        entry["at"] = max(entry["at"], at)
        if source == "crunchyroll" and show.get("crunchyroll_id"):
            entry["crunchyroll"] = f"https://www.crunchyroll.com/series/{show['crunchyroll_id']}"
        if source == "jellyfin" and show.get("jellyfin_id") and jellyfin:
            entry["jellyfin"] = f"{jellyfin}/web/#/details?id={urllib.parse.quote(str(show['jellyfin_id']))}"
    return history


def order_queue(queue, history):
    """Most recently watched first; fully watched shows wait at the end.

    Five or more shows updated on MAL in the same ten minutes is a bulk sync
    (like applying a mal-sync review), not viewing, so those shows take their
    real last-watched time from the history instead.
    """
    windows = {}
    for show in queue:
        windows[show["updatedAt"][:15]] = windows.get(show["updatedAt"][:15], 0) + 1
    for show in queue:
        seen = history.get(show["id"])
        if seen:
            show["crunchyroll"] = seen["crunchyroll"] or show["crunchyroll"]
            show["jellyfin"] = seen["jellyfin"]
            show["watchOn"] = "jellyfin" if seen["source"] == "jellyfin" and seen["jellyfin"] else ""
        if windows.get(show["updatedAt"][:15], 0) >= 5:
            show["lastWatchedAt"] = seen["at"] if seen else ""
        else:
            show["lastWatchedAt"] = show["updatedAt"]
    queue.sort(key=lambda s: s["lastWatchedAt"], reverse=True)
    queue.sort(key=lambda s: s["next"] == 0)
    return queue


def summarize(username, cid, history_path=""):
    watching = mal_list(username, cid, "watching")
    planned = [i for i in mal_list(username, cid, "plan_to_watch")
               if i["node"].get("status") in ("currently_airing", "not_yet_aired")]
    ids = [int(i["node"]["id"]) for i in watching + planned]
    media = anilist_media(ids)

    queue = [shape(i, media.get(int(i["node"]["id"])), "watching") for i in watching]
    order_queue(queue, watch_history(history_path, jellyfin_url()))
    airing = [s for s in queue + [shape(i, media.get(int(i["node"]["id"])), "plan_to_watch") for i in planned] if s["airing"]]
    airing.sort(key=lambda s: s["airing"]["at"])

    shows = {s["id"]: s for s in queue + airing}
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        for mal_id, path in zip(shows, pool.map(lambda s: cache_cover(s["id"], s["cover"]), shows.values())):
            shows[mal_id]["cover"] = path

    return {
        "ok": True,
        "error": "",
        "username": username,
        "updatedAt": dt.datetime.now(dt.timezone.utc).isoformat(),
        "canWrite": can_write(),
        "crunchyrollPwa": crunchyroll_pwa(),
        "queue": queue,
        "airing": airing,
    }


def notify_new_episodes(record):
    """Desktop notification when a watched show's aired count goes up."""
    state_path = CACHE / "aired.json"
    seen = read_json(state_path, {}) or {}
    first_run = not seen
    changed = False
    for show in record["queue"]:
        key = str(show["id"])
        if show["airing"] is None and key not in seen:
            continue
        before = int(seen.get(key, show["aired"]))
        if show["aired"] > before and not first_run:
            subprocess.run(["notify-send", "-a", "Anime", "-i", show["cover"] if show["cover"].startswith("/") else "video-television",
                            show["title"], f"Episode {show['aired']} is out"], check=False)
        if seen.get(key) != show["aired"]:
            seen[key] = show["aired"]
            changed = True
    if changed:
        write_json(state_path, seen)


def increment(mal_id):
    token = access_token()
    if not token:
        raise RuntimeError("No MyAnimeList login. Run `mal-sync login` to allow updates.")
    current = http_json(f"{MAL_API}/anime/{mal_id}?fields=my_list_status,num_episodes",
                        headers={"Authorization": f"Bearer {token}"})
    watched = int((current.get("my_list_status") or {}).get("num_episodes_watched") or 0) + 1
    total = int(current.get("num_episodes") or 0)
    if total:
        watched = min(watched, total)
    fields = {"num_watched_episodes": watched, "status": "completed" if total and watched >= total else "watching"}
    updated = http_json(f"{MAL_API}/anime/{mal_id}/my_list_status", data=urllib.parse.urlencode(fields).encode(),
                        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/x-www-form-urlencoded"},
                        method="PATCH")
    return {"ok": True, "id": mal_id, "watched": updated.get("num_episodes_watched", watched), "status": updated.get("status", fields["status"])}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--username", default=os.environ.get("MAL_USERNAME", ""))
    parser.add_argument("--client-id", default="")
    parser.add_argument("--history", default="", help="mal-sync review.json, for watch recency and Jellyfin links")
    parser.add_argument("--max-age", type=int, default=0, help="reuse a cached result younger than this many seconds")
    parser.add_argument("--notify", action="store_true", help="notify about newly aired episodes")
    parser.add_argument("--increment", type=int, metavar="MAL_ID", help="mark the next episode of a show watched")
    args = parser.parse_args(argv)

    try:
        if args.increment:
            record = increment(args.increment)
            (CACHE / "queue.json").unlink(missing_ok=True)
        else:
            cached = read_json(CACHE / "queue.json")
            if (args.max_age and cached and cached.get("ok") and cached.get("username") == args.username
                    and time.time() - (CACHE / "queue.json").stat().st_mtime < args.max_age):
                record = cached
            else:
                cid = client_id(args.client_id)
                if not args.username:
                    raise RuntimeError("Set your MyAnimeList username in the widget settings.")
                if not cid:
                    raise RuntimeError("Set a MyAnimeList client ID (myanimelist.net/apiconfig) in the widget settings.")
                record = summarize(args.username, cid, args.history)
                write_json(CACHE / "queue.json", record)
                if args.notify:
                    notify_new_episodes(record)
    except urllib.error.HTTPError as exc:
        record = {"ok": False, "error": f"{urllib.parse.urlparse(exc.url).netloc} answered {exc.code}."}
    except (urllib.error.URLError, TimeoutError, ConnectionError):
        record = {"ok": False, "error": "Offline: couldn't reach MyAnimeList or AniList."}
    except RuntimeError as exc:
        record = {"ok": False, "error": str(exc)}
    if not record.get("ok"):
        stale = read_json(CACHE / "queue.json")
        if stale and stale.get("ok") and not args.increment:
            stale["stale"] = record["error"]
            record = stale
    json.dump(record, sys.stdout, separators=(",", ":"))
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
