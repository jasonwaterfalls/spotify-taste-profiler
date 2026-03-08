"""Data extraction orchestrator: pulls from Spotify API (with caching) and loads export files."""

import json
from dataclasses import dataclass, field
from pathlib import Path

from .cache import CacheManager
from .client import SpotifyClient

EXPORTS_DIR = Path(__file__).resolve().parent.parent / "data" / "raw" / "exports"

# Cache TTLs in hours
TTL_PLAYLISTS = 24
TTL_SAVED = 24
TTL_TOP = 24
TTL_RECENT = 24
TTL_AUDIO = 168  # 7 days
TTL_ARTISTS = 720  # 30 days


@dataclass
class RawData:
    export_track_metadata: dict = field(default_factory=dict)  # track_id -> API track object (from /v1/tracks)

    playlists: list = field(default_factory=list)
    playlist_tracks: dict = field(default_factory=dict)  # playlist_id -> [items]
    saved_tracks: list = field(default_factory=list)
    top_tracks: dict = field(default_factory=dict)  # time_range -> [tracks]
    recently_played: list = field(default_factory=list)
    audio_features: dict = field(default_factory=dict)  # track_id -> features
    artist_details: dict = field(default_factory=dict)  # artist_id -> details
    streaming_history: list = field(default_factory=list)
    library_export: dict = field(default_factory=dict)
    wrapped: dict = field(default_factory=dict)
    inferences: list = field(default_factory=list)
    sound_capsule: dict = field(default_factory=dict)
    search_queries: list = field(default_factory=list)
    export_playlists: list = field(default_factory=list)
    user_prompts: dict = field(default_factory=dict)
    marquee: list = field(default_factory=list)
    follow: dict = field(default_factory=dict)


def extract_api_data(client: SpotifyClient, cache: CacheManager, force=False) -> RawData:
    """Pull all data from Spotify API with caching."""
    raw = RawData()

    # -- Playlists --
    cached = None if force else cache.get("playlists", TTL_PLAYLISTS)
    if cached:
        print("  Playlists: cached")
        raw.playlists = cached
    else:
        print("  Fetching playlists...")
        raw.playlists = client.get_playlists()
        cache.set("playlists", raw.playlists)
    print(f"    {len(raw.playlists)} playlists")

    # -- Playlist tracks (try API first, fall back to export files) --
    # Probe with the first uncached playlist to check if the endpoint is accessible.
    # If blocked, skip all remaining playlists immediately (circuit breaker handles it).
    api_playlist_track_count = 0
    playlist_api_blocked = False

    # Check if any are already cached (then we know API was working before)
    any_cached = any(
        cache.get(f"playlist_tracks_{pl['id']}", TTL_PLAYLISTS)
        for pl in raw.playlists if pl
    )

    for pl in raw.playlists:
        if not pl or playlist_api_blocked:
            continue
        pid = pl["id"]
        pname = pl["name"]
        cached_tracks = None if force else cache.get(f"playlist_tracks_{pid}", TTL_PLAYLISTS)
        if cached_tracks is not None:
            raw.playlist_tracks[pid] = cached_tracks
            api_playlist_track_count += len(cached_tracks)
        else:
            tracks = client.get_playlist_tracks(pid)
            if tracks:
                raw.playlist_tracks[pid] = tracks
                cache.set(f"playlist_tracks_{pid}", tracks)
                api_playlist_track_count += len(tracks)
            else:
                # Either empty playlist or 403 — check circuit breaker
                raw.playlist_tracks[pid] = []
                if client._blocked:
                    playlist_api_blocked = True
                    print(f"    ⚠ Playlist tracks API blocked (403) — using export files instead")

    if api_playlist_track_count > 0:
        print(f"    {api_playlist_track_count} playlist tracks via API")
    elif not playlist_api_blocked and not any_cached:
        print(f"    ⚠ Playlist tracks returned 0 — will use export files instead")

    # -- Top tracks (all 3 time ranges) --
    for tr in ("short_term", "medium_term", "long_term"):
        cached = None if force else cache.get(f"top_tracks_{tr}", TTL_TOP)
        if cached:
            raw.top_tracks[tr] = cached
        else:
            print(f"  Fetching top tracks ({tr})...")
            raw.top_tracks[tr] = client.get_top_tracks(tr)
            cache.set(f"top_tracks_{tr}", raw.top_tracks[tr])
    print(f"    Top tracks: {'/'.join(str(len(raw.top_tracks[r])) for r in ('short_term','medium_term','long_term'))}")

    # -- Saved tracks --
    cached = None if force else cache.get("saved_tracks", TTL_SAVED)
    if cached:
        print("  Saved tracks: cached")
        raw.saved_tracks = cached
    else:
        print("  Fetching saved tracks...")
        raw.saved_tracks = client.get_saved_tracks()
        cache.set("saved_tracks", raw.saved_tracks)
    print(f"    {len(raw.saved_tracks)} saved tracks")

    # -- Recently played --
    cached = None if force else cache.get("recently_played", TTL_RECENT)
    if cached:
        print("  Recently played: cached")
        raw.recently_played = cached
    else:
        print("  Fetching recently played...")
        raw.recently_played = client.get_recently_played()
        cache.set("recently_played", raw.recently_played)
    print(f"    {len(raw.recently_played)} recently played")

    # -- Collect all unique track IDs for audio features --
    all_track_ids = set()
    for item in raw.saved_tracks:
        track = (item.get("track") or item.get("item") or {})
        if track.get("id"):
            all_track_ids.add(track["id"])
    for tr_list in raw.top_tracks.values():
        for track in tr_list:
            if track.get("id"):
                all_track_ids.add(track["id"])
    for tracks in raw.playlist_tracks.values():
        for item in tracks:
            track = (item.get("track") or item.get("item") or {})
            if track and track.get("id"):
                all_track_ids.add(track["id"])
    for item in raw.recently_played:
        track = (item.get("track") or item.get("item") or {})
        if track and track.get("id"):
            all_track_ids.add(track["id"])

    # -- Audio features (only fetch uncached) --
    cached_features = None if force else cache.get("audio_features", TTL_AUDIO)
    if cached_features:
        raw.audio_features = cached_features
        cached_ids = set(raw.audio_features.keys())
        new_ids = list(all_track_ids - cached_ids)
    else:
        raw.audio_features = {}
        new_ids = list(all_track_ids)

    if new_ids:
        print(f"  Fetching audio features for {len(new_ids)} new tracks...")
        features = client.get_audio_features(new_ids)
        for f in features:
            if f and f.get("id"):
                raw.audio_features[f["id"]] = f
        cache.set("audio_features", raw.audio_features)
    else:
        print("  Audio features: all cached")

    print(f"    {len(raw.audio_features)}/{len(all_track_ids)} tracks have audio features")

    # -- Artist details --
    # First try /v1/artists (may 403 on basic-tier apps)
    all_artist_ids = set()
    for item in raw.saved_tracks:
        track = (item.get("track") or item.get("item") or {})
        for a in track.get("artists", []):
            if a.get("id"):
                all_artist_ids.add(a["id"])
    for tr_list in raw.top_tracks.values():
        for track in tr_list:
            for a in track.get("artists", []):
                if a.get("id"):
                    all_artist_ids.add(a["id"])
    for tracks in raw.playlist_tracks.values():
        for item in tracks:
            track = (item.get("track") or item.get("item") or {})
            if track:
                for a in track.get("artists", []):
                    if a.get("id"):
                        all_artist_ids.add(a["id"])

    cached_artists = None if force else cache.get("artist_details", TTL_ARTISTS)
    if cached_artists:
        raw.artist_details = cached_artists
        cached_ids = set(raw.artist_details.keys())
        new_ids = list(all_artist_ids - cached_ids)
    else:
        raw.artist_details = {}
        new_ids = list(all_artist_ids)

    if new_ids:
        print(f"  Fetching artist details for {len(new_ids)} new artists...")
        artists = client.get_artists(new_ids)
        for a in artists:
            if a and a.get("id"):
                raw.artist_details[a["id"]] = a
        if raw.artist_details:
            cache.set("artist_details", raw.artist_details)

    # Fallback: use /me/top/artists (always works) to get genre data
    if not raw.artist_details:
        print("  Falling back to top artists for genre data...")
        for tr in ("short_term", "medium_term", "long_term"):
            cached_top = None if force else cache.get(f"top_artists_{tr}", TTL_TOP)
            if cached_top:
                top_artists = cached_top
            else:
                top_artists = client.get_top_artists(tr)
                cache.set(f"top_artists_{tr}", top_artists)
            for a in top_artists:
                if a and a.get("id") and a["id"] not in raw.artist_details:
                    raw.artist_details[a["id"]] = a
        if raw.artist_details:
            cache.set("artist_details", raw.artist_details)
        print(f"    Got genre data for {len(raw.artist_details)} top artists")
    else:
        print(f"    {len(raw.artist_details)}/{len(all_artist_ids)} artists have details")

    return raw


def load_export_files(raw: RawData):
    """Load Spotify account data export files from data/raw/exports/."""
    print("\n  Loading export files...")

    # Streaming history
    history = []
    for path in sorted(EXPORTS_DIR.glob("StreamingHistory_music_*.json")):
        with open(path, encoding="utf-8") as f:
            history.extend(json.load(f))
    history.sort(key=lambda e: e.get("endTime", ""))
    raw.streaming_history = history
    print(f"    Streaming history: {len(history)} entries")

    # YourLibrary.json
    lib_path = EXPORTS_DIR / "YourLibrary.json"
    if lib_path.exists():
        with open(lib_path, encoding="utf-8") as f:
            data = json.load(f)
        raw.library_export = {
            "tracks": data.get("tracks", []),
            "albums": data.get("albums", []),
            "artists": data.get("artists", []),
            "bannedTracks": data.get("bannedTracks", []),
            "bannedArtists": data.get("bannedArtists", []),
        }
        print(f"    Library: {len(raw.library_export['tracks'])} tracks, {len(raw.library_export['artists'])} artists")

    # Wrapped
    wrapped_path = EXPORTS_DIR / "Wrapped2025.json"
    if wrapped_path.exists():
        with open(wrapped_path, encoding="utf-8") as f:
            raw.wrapped = json.load(f)
        print("    Wrapped 2025: loaded")

    # Inferences
    inf_path = EXPORTS_DIR / "Inferences.json"
    if inf_path.exists():
        with open(inf_path, encoding="utf-8") as f:
            all_tags = json.load(f).get("inferences", [])
        raw.inferences = [
            tag for tag in all_tags
            if "_" in tag and not all(c in "0123456789abcdef-" for c in tag)
        ]
        print(f"    Inferences: {len(raw.inferences)} readable tags")

    # Sound Capsule
    sc_path = EXPORTS_DIR / "YourSoundCapsule.json"
    if sc_path.exists():
        with open(sc_path, encoding="utf-8") as f:
            raw.sound_capsule = json.load(f)
        print("    Sound Capsule: loaded")

    # Search Queries
    sq_path = EXPORTS_DIR / "SearchQueries.json"
    if sq_path.exists():
        with open(sq_path, encoding="utf-8") as f:
            raw.search_queries = json.load(f)
        print(f"    Search queries: {len(raw.search_queries)} entries")

    # Export playlists (Playlist1.json, Playlist2.json)
    for pl_path in sorted(EXPORTS_DIR.glob("Playlist*.json")):
        with open(pl_path, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and "playlists" in data:
            raw.export_playlists.extend(data["playlists"])
        elif isinstance(data, list):
            raw.export_playlists.extend(data)
    print(f"    Export playlists: {len(raw.export_playlists)} playlists")

    # UserPrompts
    up_path = EXPORTS_DIR / "UserPrompts.json"
    if up_path.exists():
        with open(up_path, encoding="utf-8") as f:
            raw.user_prompts = json.load(f)
        print("    User prompts: loaded")

    # Marquee
    m_path = EXPORTS_DIR / "Marquee.json"
    if m_path.exists():
        with open(m_path, encoding="utf-8") as f:
            raw.marquee = json.load(f)
        print(f"    Marquee: loaded")

    # Follow
    f_path = EXPORTS_DIR / "Follow.json"
    if f_path.exists():
        with open(f_path, encoding="utf-8") as f:
            raw.follow = json.load(f)
        print("    Follow: loaded")

    return raw


def enrich_export_tracks(raw: RawData, client: SpotifyClient, cache: CacheManager, force=False):
    """Fetch full track metadata for tracks found in export playlists but not in API data.

    This fills the gap when the playlist tracks API endpoint is restricted (403).
    Uses /v1/tracks which is a basic catalog endpoint and should be accessible.
    """
    # Collect all track IDs we already have full metadata for
    known_ids = set()
    for item in raw.saved_tracks:
        t = item.get("track") or item.get("item") or {}
        if t.get("id"):
            known_ids.add(t["id"])
    for tr_list in raw.top_tracks.values():
        for t in tr_list:
            if t.get("id"):
                known_ids.add(t["id"])
    for item in raw.recently_played:
        t = item.get("track") or item.get("item") or {}
        if t and t.get("id"):
            known_ids.add(t["id"])

    # Collect track IDs from export playlists that we DON'T have metadata for
    export_ids = set()
    for pl in raw.export_playlists:
        if not isinstance(pl, dict):
            continue
        for item in pl.get("items", []):
            if not isinstance(item, dict):
                continue
            track = item.get("track", {})
            if not isinstance(track, dict):
                continue
            uri = track.get("trackUri", "")
            if uri.startswith("spotify:track:"):
                tid = uri.split(":")[-1]
                if tid not in known_ids:
                    export_ids.add(tid)

    if not export_ids:
        print(f"    Export playlists: all track IDs already have metadata")
        return

    # Check cache
    cached = None if force else cache.get("export_track_metadata", ttl_hours=168)
    if cached:
        raw.export_track_metadata = cached
        already_cached = set(cached.keys())
        new_ids = list(export_ids - already_cached)
    else:
        raw.export_track_metadata = {}
        new_ids = list(export_ids)

    if not new_ids:
        print(f"    Export track metadata: all cached ({len(raw.export_track_metadata)} tracks)")
        return

    print(f"    Fetching metadata for {len(new_ids)} tracks from export playlists...")
    tracks = client.get_tracks_batch(new_ids)
    if tracks:
        for t in tracks:
            if t and t.get("id"):
                raw.export_track_metadata[t["id"]] = t
        cache.set("export_track_metadata", raw.export_track_metadata)
        print(f"    Got metadata for {len(raw.export_track_metadata)} export-only tracks")
    else:
        print(f"    ℹ Playlist tracks will use export name/artist/album data (API restricted)")
