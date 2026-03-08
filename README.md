# Spotify Taste Profiler

Pulls your Spotify data (API + account export) and normalizes it into an AI-ready music taste profile. Built for generating better [Prompted Playlist](https://newsroom.spotify.com/2024-10-07/spotify-ai-playlist-new-features/) prompts.

## Output

- `data/output/music_taste_profile.md` — paste directly into Claude/ChatGPT for playlist prompt help
- `data/output/music_taste_profile.json` — structured data for programmatic use

## Setup

1. Create a Spotify app at [developer.spotify.com](https://developer.spotify.com/dashboard) with redirect URI `http://127.0.0.1:8888/callback`
2. Copy `.env.example` to `.env` and fill in your credentials
3. Create the virtual environment and install dependencies:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```
4. Place your [Spotify account data export](https://www.spotify.com/account/privacy/) files in `data/raw/exports/`

## Running

```bash
# Quick run — uses cache, skips slow streaming history resolution (~30 sec)
.venv/bin/python -m src --skip-resolve

# Full run — resolves streaming history via Search API (~19 min first time)
.venv/bin/python -m src

# Force re-fetch all API data, bypass cache
.venv/bin/python -m src --force-refresh
```

> **Note:** Spotify's Search API has a daily quota of ~700 requests. The full resolve run will hit this limit and save progress automatically. Re-run the next day to continue — it picks up where it left off.

## Pipeline

```
Auth → Extract → Resolve → Normalize → Profile
```

| Stage | File | What it does |
|---|---|---|
| Auth | `src/auth.py` | OAuth2 flow, opens browser |
| Extract | `src/extract.py` | Pulls API data + loads export files |
| Resolve | `src/resolve.py` | Links streaming history to track IDs |
| Normalize | `src/normalize.py` | Merges all sources into canonical track/artist records |
| Profile | `src/profile.py` | Builds the taste profile JSON + markdown |

## Data Sources

| Source | What's used |
|---|---|
| Spotify API `/me/tracks` | All saved/liked tracks |
| Spotify API `/me/top/tracks` | Top 50 tracks × 3 time ranges |
| Spotify API `/me/player/recently-played` | Last 50 plays |
| `Playlist1.json`, `Playlist2.json` | All 92 playlists with full track lists |
| `StreamingHistory_music_*.json` | Complete play history |
| `YourLibrary.json` | Followed artists, saved albums |
| `Wrapped2025.json`, `YourSoundCapsule.json` | Annual summaries |
| `Inferences.json` | Spotify's inferred interest tags |

## Caching

API responses are cached in `data/raw/api/` with TTLs:

| Data | TTL |
|---|---|
| Playlists, saved tracks, top tracks | 24 hours |
| Audio features | 7 days |
| Artist details | 30 days |
| Search resolutions | Permanent |

## API Limitations

Spotify restricts development-mode apps to `/me/` endpoints only (post-Nov 2024). The following are blocked and gracefully skipped:

- `/v1/playlists/{id}/tracks` → falls back to export files
- `/v1/audio-features` → audio fingerprint section left empty
- `/v1/artists` → genre data unavailable (top artists fallback also returns no genres)
- `/v1/tracks` → export playlist tracks use name/artist/album from export only

## Re-running

After the first full run, subsequent runs complete in under 30 seconds using cached data. The only slow part is Phase 3 search resolution, which only runs when there are new unresolved streaming history entries.
