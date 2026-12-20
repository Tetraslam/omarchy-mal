import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location("mal_queue", Path(__file__).resolve().parents[1] / "mal_queue.py")
mq = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mq)


def item(mal_id, watched, total, updated="2026-08-13T02:18:00+00:00", status="finished_airing"):
    return {
        "node": {"id": mal_id, "title": f"Romaji {mal_id}", "num_episodes": total, "status": status,
                 "alternative_titles": {"en": ""}, "main_picture": {"medium": "https://cdn/x.jpg"}},
        "list_status": {"num_episodes_watched": watched, "updated_at": updated},
    }


def media(mal_id, status="FINISHED", episodes=12, next_episode=None, links=None):
    return {
        "idMal": mal_id,
        "title": {"english": f"English {mal_id}", "romaji": f"Romaji {mal_id}"},
        "episodes": episodes,
        "status": status,
        "nextAiringEpisode": {"episode": next_episode, "airingAt": 1_800_000_000} if next_episode else None,
        "coverImage": {"large": "https://cdn/large.jpg", "color": "#e49350"},
        "externalLinks": links or [],
    }


class Aired(unittest.TestCase):
    def test_airing_counts_episodes_before_the_next(self):
        self.assertEqual(mq.aired_count(media(1, "RELEASING", 12, next_episode=5), 12), 4)

    def test_finished_and_upcoming(self):
        self.assertEqual(mq.aired_count(media(1, "FINISHED"), 12), 12)
        self.assertEqual(mq.aired_count(media(1, "NOT_YET_RELEASED"), 12), 0)


class Shape(unittest.TestCase):
    def test_watching_show(self):
        show = mq.shape(item(7, 3, 12), media(7, "RELEASING", 12, next_episode=6), "watching")
        self.assertEqual(show["title"], "English 7")
        self.assertEqual((show["next"], show["aired"], show["behind"]), (4, 5, 2))
        self.assertEqual(show["airing"]["episode"], 6)
        self.assertEqual(show["color"], "#e49350")

    def test_fully_watched_has_no_next(self):
        self.assertEqual(mq.shape(item(7, 12, 12), media(7), "watching")["next"], 0)

    def test_planned_shows_are_never_behind(self):
        self.assertEqual(mq.shape(item(7, 0, 12), media(7), "plan_to_watch")["behind"], 0)

    def test_crunchyroll_link_is_upgraded_to_https(self):
        links = [{"site": "Official Site", "url": "https://x"}, {"site": "Crunchyroll", "url": "http://www.crunchyroll.com/x"}]
        self.assertEqual(mq.shape(item(7, 0, 12), media(7, links=links), "watching")["crunchyroll"], "https://www.crunchyroll.com/x")

    def test_without_anilist_falls_back_to_mal(self):
        show = mq.shape(item(7, 1, 12), None, "watching")
        self.assertEqual(show["title"], "Romaji 7")
        self.assertEqual(show["cover"], "https://cdn/x.jpg")


class Ordering(unittest.TestCase):
    def history(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as handle:
            json.dump({"shows": [
                {"mal_id": 1, "last_watched_at": "2026-08-10T00:00:00Z", "crunchyroll_id": "GA"},
                {"mal_id": 2, "last_watched_at": "2026-07-01T00:00:00Z", "crunchyroll_id": "GB"},
                {"mal_id": 2, "last_watched_at": "2026-07-05T00:00:00Z"},
                {"mal_id": 3, "last_watched_at": "2026-08-12T00:00:00Z"},
            ]}, handle)
        return mq.watch_history(handle.name)

    def test_history_keeps_latest_watch_and_series_url(self):
        history = self.history()
        self.assertEqual(history[2]["at"], "2026-07-05T00:00:00Z")
        self.assertEqual(history[2]["crunchyroll"], "https://www.crunchyroll.com/series/GB")

    def test_bulk_sync_dates_defer_to_history(self):
        queue = [mq.shape(item(i, 1, 12), None, "watching") for i in range(1, 7)]
        mq.order_queue(queue, self.history())
        self.assertEqual([s["id"] for s in queue[:3]], [3, 1, 2])

    def test_real_updates_beat_history(self):
        queue = [mq.shape(item(i, 1, 12), None, "watching") for i in range(1, 7)]
        queue[4] = mq.shape(item(5, 2, 12, updated="2026-10-20T18:00:00+00:00"), None, "watching")
        mq.order_queue(queue, self.history())
        self.assertEqual(queue[0]["id"], 5)

    def test_fully_watched_goes_last(self):
        queue = [mq.shape(item(1, 12, 12, updated="2026-10-20T00:00:00+00:00"), None, "watching"),
                 mq.shape(item(2, 1, 12, updated="2026-01-01T00:00:00+00:00"), None, "watching")]
        mq.order_queue(queue, {})
        self.assertEqual([s["id"] for s in queue], [2, 1])


class Sources(unittest.TestCase):
    """mal-sync review files that mix Crunchyroll and Jellyfin entries."""

    def history(self, shows, jellyfin="http://jelly:8096"):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as handle:
            json.dump({"shows": shows}, handle)
        return mq.watch_history(handle.name, jellyfin)

    def test_latest_watch_picks_the_source(self):
        history = self.history([
            {"source": "crunchyroll", "crunchyroll_id": "GA", "mal_id": 1, "last_watched_at": "2026-08-01T00:00:00Z"},
            {"source": "jellyfin", "jellyfin_id": "abc", "mal_id": 1, "last_watched_at": "2026-09-01T00:00:00Z",
             "notes": ["1 partially watched episode is not counted."]},
            {"source": "jellyfin", "jellyfin_id": "def", "mal_id": 2, "last_watched_at": "2026-06-01T00:00:00Z"},
            {"crunchyroll_id": "GB", "mal_id": 2, "last_watched_at": "2026-07-01T00:00:00Z"},
        ])
        self.assertEqual(history[1]["source"], "jellyfin")
        self.assertEqual(history[1]["at"], "2026-09-01T00:00:00Z")
        self.assertEqual(history[1]["crunchyroll"], "https://www.crunchyroll.com/series/GA")
        self.assertEqual(history[1]["jellyfin"], "http://jelly:8096/web/#/details?id=abc")
        self.assertEqual(history[2]["source"], "crunchyroll")
        self.assertEqual(history[2]["crunchyroll"], "https://www.crunchyroll.com/series/GB")

    def test_excluded_entries_are_ignored(self):
        history = self.history([
            {"source": "jellyfin", "jellyfin_id": "abc", "mal_id": 1, "include": False,
             "last_watched_at": "2026-09-01T00:00:00Z",
             "notes": ["26 episodes watched but the selected MAL entry has 12; ..."]},
            {"source": "jellyfin", "jellyfin_id": "def", "mal_id": None, "include": False},
        ])
        self.assertEqual(history, {})

    def test_no_jellyfin_server_means_no_link(self):
        history = self.history([{"source": "jellyfin", "jellyfin_id": "abc", "mal_id": 1,
                                 "last_watched_at": "2026-09-01T00:00:00Z"}], jellyfin="")
        self.assertEqual(history[1]["jellyfin"], "")
        queue = [mq.shape(item(1, 1, 12), None, "watching")]
        mq.order_queue(queue, history)
        self.assertEqual(queue[0]["watchOn"], "")

    def test_queue_watches_on_jellyfin_when_last_seen_there(self):
        history = self.history([
            {"source": "crunchyroll", "crunchyroll_id": "GA", "mal_id": 1, "last_watched_at": "2026-08-01T00:00:00Z"},
            {"source": "jellyfin", "jellyfin_id": "abc", "mal_id": 1, "last_watched_at": "2026-09-01T00:00:00Z"},
            {"source": "crunchyroll", "crunchyroll_id": "GB", "mal_id": 2, "last_watched_at": "2026-09-02T00:00:00Z"},
        ])
        queue = [mq.shape(item(i, 1, 12), None, "watching") for i in (1, 2, 3)]
        mq.order_queue(queue, history)
        shows = {s["id"]: s for s in queue}
        self.assertEqual((shows[1]["watchOn"], shows[1]["jellyfin"]), ("jellyfin", "http://jelly:8096/web/#/details?id=abc"))
        self.assertEqual(shows[2]["watchOn"], "")
        self.assertEqual(shows[3]["jellyfin"], "")

    def test_jellyfin_url_comes_from_mal_sync_config(self):
        import os
        original, env = mq.MAL_SYNC, os.environ.pop("JELLYFIN_URL", None)
        mq.MAL_SYNC = Path(tempfile.mkdtemp())
        try:
            self.assertEqual(mq.jellyfin_url(), "")
            (mq.MAL_SYNC / "config.json").write_text(json.dumps({"jellyfin_url": "http://jelly:8096/"}))
            self.assertEqual(mq.jellyfin_url(), "http://jelly:8096")
            os.environ["JELLYFIN_URL"] = "https://media.example"
            self.assertEqual(mq.jellyfin_url(), "https://media.example")
        finally:
            mq.MAL_SYNC = original
            os.environ.pop("JELLYFIN_URL", None)
            if env is not None:
                os.environ["JELLYFIN_URL"] = env


class Errors(unittest.TestCase):
    def test_missing_username_is_reported(self):
        import contextlib
        import io
        out = io.StringIO()
        original = mq.CACHE
        mq.CACHE = Path(tempfile.mkdtemp())
        try:
            with contextlib.redirect_stdout(out):
                mq.main(["--client-id", "x"])
        finally:
            mq.CACHE = original
        record = json.loads(out.getvalue())
        self.assertFalse(record["ok"])
        self.assertIn("username", record["error"])


if __name__ == "__main__":
    unittest.main()
