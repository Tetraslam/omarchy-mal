# Anime for Omarchy

Your [MyAnimeList](https://myanimelist.net) queue in the Omarchy bar.

- **Up next**: the show you were last watching, with its cover art, the next episode, and a progress bar in the show's own color. **Watch** opens it on Crunchyroll (in the Crunchyroll web app if you've installed one with firefoxpwa), or on Jellyfin if that's where you last watched it; **+1 watched** marks the episode on MAL.
- **Continue watching**: the rest of your watching list, most recently watched first. Hover a row for its +1. Shows you've finished but never marked completed wait at the end; +1 completes them.
- **Airing**: countdowns for anything you watch or plan to watch that's still airing. When an episode of something you watch comes out, you get a notification.
- **Bar**: a Crunchyroll mark in the bar's color, plus a countdown when an episode you're watching airs within a day.

Covers come from AniList and are cached under `~/.cache/omarchy-mal`, so the panel draws instantly and works offline from the last list.

## Install

```bash
omarchy plugin add https://github.com/tetraslam/omarchy-mal --enable
omarchy bar set tetraslam.mal username YourMALName
```

Reading your list needs a MyAnimeList client ID: register one at <https://myanimelist.net/apiconfig> and set `clientId`, or export `MAL_CLIENT_ID`. Your list must be public.

### With mal-sync

[mal-sync](https://github.com/tetraslam/mal-sync) pushes Crunchyroll and Jellyfin watch history to MAL. If you use it, the widget picks up its client ID, uses its login for **+1** (no login, no +1 button), and can order the queue by when you actually last watched each show:

```bash
omarchy bar set tetraslam.mal historyFile '~/path/to/mal-sync/review.json'
omarchy bar set tetraslam.mal syncCommand 'cd ~/path/to/mal-sync && uv run mal-sync fetch --source crunchyroll --source jellyfin && uv run mal-sync apply review.json'
```

`syncCommand` adds a **Sync history** button that runs it in a floating terminal; pass the `--source` flags for whichever services you use. Review entries mal-sync excludes (unresolved matches, gaps in watched episodes, more episodes than the MAL entry has) are ignored. When a show was last watched on Jellyfin and mal-sync's config has `jellyfin_url` (or `JELLYFIN_URL` is set), **Watch** opens it in Jellyfin's web client.

## Keys

| Key | Action |
|---|---|
| `j` / `k` | Move between shows |
| Enter | Watch |
| `+` | Mark the next episode watched |
| `m` | Open on MyAnimeList |
| `a` | Show the whole list |
| `s` | Sync |
| `r` | Refresh |

Right-click the bar icon to jump straight into what's up next.

## Settings

| Key | Default | |
|---|---|---|
| `username` | | MyAnimeList username |
| `clientId` | | MAL client ID; falls back to `MAL_CLIENT_ID` and mal-sync's config |
| `historyFile` | | mal-sync `review.json`, for watch-recency ordering and Jellyfin links |
| `syncCommand` | | Command behind the Sync button |
| `refreshMinutes` | `30` | How often the list refreshes and new episodes are checked |

## Development

```bash
python3 mal_queue.py --username YourMALName | jq .
python3 -m unittest discover -s tests
```

The Crunchyroll mark is from [Simple Icons](https://simpleicons.org) (CC0).

## License

MIT
