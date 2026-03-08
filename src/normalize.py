"""Normalization pipeline: merges all data sources into canonical track/artist registries."""

import json
import re
from collections import defaultdict
from pathlib import Path

OUTPUT_DIR = Path(__file__).resolve().parent.parent / "data" / "normalized"

# Genre normalization: map Spotify's verbose genres to parent categories
GENRE_MAP = {
    "rock": ["rock", "punk", "grunge", "emo", "post-punk", "shoegaze", "garage", "stoner"],
    "indie": ["indie", "chamber pop", "dream pop", "lo-fi", "bedroom"],
    "folk": ["folk", "americana", "bluegrass", "singer-songwriter", "country"],
    "electronic": ["electronic", "edm", "house", "techno", "dubstep", "drum and bass",
                    "dnb", "trance", "electro", "synth", "bass music", "glitch",
                    "ambient", "downtempo", "chillwave", "synthwave", "future bass"],
    "pop": ["pop", "dance pop", "electropop", "art pop", "k-pop"],
    "hip-hop": ["hip hop", "rap", "trap", "boom bap", "grime"],
    "r&b": ["r&b", "soul", "neo soul", "funk"],
    "jazz": ["jazz", "bebop", "fusion"],
    "classical": ["classical", "orchestral", "chamber", "baroque"],
    "metal": ["metal", "doom", "thrash", "death metal", "black metal"],
    "reggae": ["reggae", "ska", "dub"],
    "latin": ["latin", "reggaeton", "salsa", "bossa"],
    "blues": ["blues"],
    "world": ["world", "afrobeat", "celtic"],
}


def _classify_genre(genre_str):
    """Map a Spotify genre string to a parent category."""
    g = genre_str.lower()
    for parent, keywords in GENRE_MAP.items():
        for kw in keywords:
            if kw in g:
                return parent
    return "other"


def _parse_release_year(release_date):
    """Extract year from release_date string (YYYY, YYYY-MM, or YYYY-MM-DD)."""
    if not release_date:
        return None
    match = re.match(r"(\d{4})", str(release_date))
    return int(match.group(1)) if match else None


def _decade_label(year):
    if not year:
        return "unknown"
    if year < 2000:
        return "pre-2000"
    decade = (year // 10) * 10
    return f"{decade}s"


def _extract_track(track_obj):
    """Extract canonical fields from a Spotify track object."""
    if not track_obj:
        return None
    album = track_obj.get("album") or {}
    return {
        "track_id": track_obj.get("id"),
        "name": track_obj.get("name", ""),
        "artist_ids": [a["id"] for a in track_obj.get("artists", []) if a.get("id")],
        "artist_names": [a["name"] for a in track_obj.get("artists", [])],
        "album_name": album.get("name", ""),
        "album_id": album.get("id"),
        "release_date": album.get("release_date", ""),
        "duration_ms": track_obj.get("duration_ms"),
        "popularity": track_obj.get("popularity"),
        "explicit": track_obj.get("explicit", False),
    }


def normalize(raw, resolved_history):
    """Build canonical track and artist registries from all data sources."""
    tracks = {}  # track_id -> canonical record
    artists = {}  # artist_id -> canonical record

    def _ensure_track(track_obj):
        """Add or merge a track into the registry."""
        info = _extract_track(track_obj)
        if not info or not info["track_id"]:
            return None
        tid = info["track_id"]
        if tid not in tracks:
            year = _parse_release_year(info["release_date"])
            tracks[tid] = {
                **info,
                "release_year": year,
                "release_decade": _decade_label(year),
                "audio_features": None,
                "sources": {
                    "saved": False,
                    "saved_at": None,
                    "playlists": [],
                    "top_rank": {"short_term": None, "medium_term": None, "long_term": None},
                    "recently_played": False,
                    "in_library_export": False,
                    "in_streaming_history": False,
                },
                "streaming_stats": {
                    "total_plays": 0,
                    "total_ms_played": 0,
                    "first_played": None,
                    "last_played": None,
                    "full_listens": 0,
                    "skips": 0,
                },
            }
        else:
            # Merge: fill missing fields
            existing = tracks[tid]
            if not existing["popularity"] and info["popularity"]:
                existing["popularity"] = info["popularity"]
            if not existing["release_date"] and info["release_date"]:
                existing["release_date"] = info["release_date"]
                year = _parse_release_year(info["release_date"])
                existing["release_year"] = year
                existing["release_decade"] = _decade_label(year)
            if not existing["duration_ms"] and info["duration_ms"]:
                existing["duration_ms"] = info["duration_ms"]
        return tid

    # -- 1. Saved tracks --
    print("  Merging saved tracks...")
    for item in raw.saved_tracks:
        track = item.get("track") or item.get("item")
        if not track:
            continue
        tid = _ensure_track(track)
        if tid:
            tracks[tid]["sources"]["saved"] = True
            tracks[tid]["sources"]["saved_at"] = item.get("added_at")

    # -- 2. Playlist tracks --
    print("  Merging playlist tracks...")
    for pid, items in raw.playlist_tracks.items():
        # Find playlist name
        pname = None
        for pl in raw.playlists:
            if pl and pl.get("id") == pid:
                pname = pl["name"]
                break
        for item in items:
            if not item:
                continue
            track = item.get("track") or item.get("item")
            if not track:
                continue
            tid = _ensure_track(track)
            if tid and pname and pname not in tracks[tid]["sources"]["playlists"]:
                tracks[tid]["sources"]["playlists"].append(pname)

    # -- 3. Top tracks --
    print("  Merging top tracks...")
    for time_range, tr_list in raw.top_tracks.items():
        for i, track in enumerate(tr_list, 1):
            tid = _ensure_track(track)
            if tid:
                tracks[tid]["sources"]["top_rank"][time_range] = i

    # -- 4. Recently played --
    print("  Merging recently played...")
    for item in raw.recently_played:
        track = item.get("track") or item.get("item")
        if not track:
            continue
        tid = _ensure_track(track)
        if tid:
            tracks[tid]["sources"]["recently_played"] = True

    # -- 5. Library export --
    print("  Merging library export...")
    for entry in raw.library_export.get("tracks", []):
        uri = entry.get("uri", "")
        if uri.startswith("spotify:track:"):
            tid = uri.split(":")[-1]
            if tid in tracks:
                tracks[tid]["sources"]["in_library_export"] = True

    # -- 6. Audio features --
    print("  Attaching audio features...")
    feature_fields = [
        "danceability", "energy", "valence", "acousticness",
        "instrumentalness", "speechiness", "liveness",
        "tempo", "loudness", "key", "mode", "time_signature",
    ]
    features_attached = 0
    for tid, track in tracks.items():
        feat = raw.audio_features.get(tid)
        if feat:
            track["audio_features"] = {f: feat.get(f) for f in feature_fields}
            features_attached += 1
    print(f"    {features_attached}/{len(tracks)} tracks have audio features")

    # -- 7. Streaming history stats --
    print("  Computing streaming stats...")
    for entry in resolved_history.get("entries", []):
        tid = entry.get("track_id")
        if not tid or tid not in tracks:
            continue
        tracks[tid]["sources"]["in_streaming_history"] = True
        stats = tracks[tid]["streaming_stats"]
        stats["total_plays"] += 1
        stats["total_ms_played"] += entry.get("ms_played", 0)
        if entry.get("is_skip"):
            stats["skips"] += 1
        else:
            stats["full_listens"] += 1
        end_time = entry.get("end_time", "")
        if end_time:
            if not stats["first_played"] or end_time < stats["first_played"]:
                stats["first_played"] = end_time
            if not stats["last_played"] or end_time > stats["last_played"]:
                stats["last_played"] = end_time

    # -- 8. Export playlists (primary source when API playlist tracks are blocked) --
    print("  Merging export playlists...")
    playlist_membership = []
    export_new = 0
    export_linked = 0

    for pl in raw.export_playlists:
        if not isinstance(pl, dict):
            continue
        name = pl.get("name", "")
        items = pl.get("items", [])
        track_ids = []

        for item in items:
            if not isinstance(item, dict):
                continue
            track_node = item.get("track", {})
            if not isinstance(track_node, dict):
                continue
            uri = track_node.get("trackUri", "")
            if not uri.startswith("spotify:track:"):
                continue
            tid = uri.split(":")[-1]
            track_ids.append(tid)

            if tid in tracks:
                # Already known — just add playlist membership
                if name not in tracks[tid]["sources"]["playlists"]:
                    tracks[tid]["sources"]["playlists"].append(name)
                    export_linked += 1
            else:
                # New track — build from enriched metadata if available,
                # fall back to sparse export data
                api_obj = raw.export_track_metadata.get(tid)
                if api_obj:
                    _ensure_track(api_obj)
                    if tid in tracks:
                        tracks[tid]["sources"]["playlists"].append(name)
                        export_new += 1
                else:
                    # Minimal record from export data (no track_id from API, just name)
                    year = None
                    tracks[tid] = {
                        "track_id": tid,
                        "name": track_node.get("trackName", ""),
                        "artist_ids": [],
                        "artist_names": [track_node.get("artistName", "")],
                        "album_name": track_node.get("albumName", ""),
                        "album_id": None,
                        "release_date": "",
                        "release_year": None,
                        "release_decade": "unknown",
                        "duration_ms": None,
                        "popularity": None,
                        "explicit": None,
                        "audio_features": None,
                        "sources": {
                            "saved": False,
                            "saved_at": None,
                            "playlists": [name],
                            "top_rank": {"short_term": None, "medium_term": None, "long_term": None},
                            "recently_played": False,
                            "in_library_export": False,
                            "in_streaming_history": False,
                        },
                        "streaming_stats": {
                            "total_plays": 0,
                            "total_ms_played": 0,
                            "first_played": None,
                            "last_played": None,
                            "full_listens": 0,
                            "skips": 0,
                        },
                    }
                    export_new += 1

        playlist_membership.append({
            "name": name,
            "track_count": len(track_ids),
            "track_ids": track_ids,
        })

    print(f"    Export playlists: {export_new} new tracks added, {export_linked} playlist links added")

    # -- Build artist registry --
    print("  Building artist registry...")
    artist_track_counts = defaultdict(int)
    artist_stream_counts = defaultdict(int)
    artist_ms_streamed = defaultdict(int)
    artist_playlists = defaultdict(set)

    for tid, track in tracks.items():
        for aid in track["artist_ids"]:
            artist_track_counts[aid] += 1
            artist_stream_counts[aid] += track["streaming_stats"]["total_plays"]
            artist_ms_streamed[aid] += track["streaming_stats"]["total_ms_played"]
            for pl in track["sources"]["playlists"]:
                artist_playlists[aid].add(pl)

    followed_artists = set()
    for entry in raw.library_export.get("artists", []):
        uri = entry.get("uri", "")
        if uri.startswith("spotify:artist:"):
            followed_artists.add(uri.split(":")[-1])

    for aid, details in raw.artist_details.items():
        raw_genres = details.get("genres", [])
        primary = list({_classify_genre(g) for g in raw_genres}) if raw_genres else []
        artists[aid] = {
            "artist_id": aid,
            "name": details.get("name", ""),
            "genres": raw_genres,
            "primary_genres": primary,
            "popularity": details.get("popularity"),
            "followers": (details.get("followers") or {}).get("total"),
            "track_count": artist_track_counts.get(aid, 0),
            "playlist_appearances": len(artist_playlists.get(aid, set())),
            "total_streams": artist_stream_counts.get(aid, 0),
            "total_ms_streamed": artist_ms_streamed.get(aid, 0),
            "is_followed": aid in followed_artists,
        }

    # -- Write output --
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    with open(OUTPUT_DIR / "tracks.json", "w", encoding="utf-8") as f:
        json.dump(tracks, f, indent=2, default=str)

    with open(OUTPUT_DIR / "artists.json", "w", encoding="utf-8") as f:
        json.dump(artists, f, indent=2, default=str)

    with open(OUTPUT_DIR / "listening_history.json", "w", encoding="utf-8") as f:
        json.dump(resolved_history, f, indent=2, default=str)

    with open(OUTPUT_DIR / "playlist_membership.json", "w", encoding="utf-8") as f:
        json.dump({"playlists": playlist_membership}, f, indent=2, default=str)

    print(f"\n  Normalized: {len(tracks)} tracks, {len(artists)} artists")
    print(f"  Output written to data/normalized/")

    return tracks, artists, playlist_membership
