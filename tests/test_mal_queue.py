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
