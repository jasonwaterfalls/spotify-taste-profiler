"""Resolve streaming history entries (artist+track name) to Spotify track IDs."""

import difflib
import json
from pathlib import Path

from .cache import CacheManager
from .client import SpotifyClient, QuotaExceeded

RESOLUTION_CACHE_KEY = "resolved_track_ids"


def _build_name_index(raw):
    """Build a lookup from (artist_lower, track_lower) -> track_id using all known tracks."""
    index = {}

    # From saved tracks
    for item in raw.saved_tracks:
        track = item.get("track") or item.get("item") or {}
        if not track.get("id"):
            continue
        for artist in track.get("artists", []):
            key = (artist["name"].lower(), track["name"].lower())
            index[key] = track["id"]

    # From top tracks
    for tr_list in raw.top_tracks.values():
        for track in tr_list:
            if not track.get("id"):
                continue
            for artist in track.get("artists", []):
                key = (artist["name"].lower(), track["name"].lower())
                index[key] = track["id"]

    # From playlist tracks
    for tracks in raw.playlist_tracks.values():
        for item in tracks:
            track = item.get("track") or item.get("item") or {}
            if not track or not track.get("id"):
                continue
            for artist in track.get("artists", []):
                key = (artist["name"].lower(), track["name"].lower())
                index[key] = track["id"]

    # From recently played
    for item in raw.recently_played:
        track = item.get("track") or item.get("item") or {}
        if not track or not track.get("id"):
            continue
        for artist in track.get("artists", []):
            key = (artist["name"].lower(), track["name"].lower())
            index[key] = track["id"]

    # From library export (uses spotify:track:ID format)
    for entry in raw.library_export.get("tracks", []):
        uri = entry.get("uri", "")
        if uri.startswith("spotify:track:"):
            tid = uri.split(":")[-1]
            key = (entry.get("artist", "").lower(), entry.get("track", "").lower())
            index[key] = tid

    return index


def _build_artist_index(name_index):
    """Group name_index entries by artist for fast fuzzy lookup."""
    from collections import defaultdict
    artist_tracks = defaultdict(list)  # artist_lower -> [(track_lower, tid)]
    for (artist, track), tid in name_index.items():
        artist_tracks[artist].append((track, tid))
    return artist_tracks


def _fuzzy_match(artist, track, name_index, threshold=0.90, _artist_index={}):
    """Try fuzzy matching. Uses artist-grouped index for speed."""
    if not _artist_index:
        _artist_index.update(_build_artist_index(name_index))

    artist_lower = artist.lower()
    track_lower = track.lower()

    # Only compare against artists with similar names
    best_score = 0
    best_id = None

    for idx_artist, track_list in _artist_index.items():
        # Quick length filter before expensive comparison
        if abs(len(artist_lower) - len(idx_artist)) > 5:
            continue
        artist_ratio = difflib.SequenceMatcher(None, artist_lower, idx_artist).ratio()
        if artist_ratio < 0.85:
            continue
        # This artist is a match — now check tracks
        for idx_track, tid in track_list:
            track_ratio = difflib.SequenceMatcher(None, track_lower, idx_track).ratio()
            combined = (artist_ratio + track_ratio) / 2
            if combined > best_score and combined >= threshold:
                best_score = combined
                best_id = tid

    return best_id


def resolve_streaming_history(raw, client: SpotifyClient, cache: CacheManager, skip_search=False):
    """Resolve streaming history entries to track IDs using 3 phases.

    Returns:
        dict with 'entries' (list of resolved entries) and 'stats' (resolution stats)
    """
    # Load previously resolved IDs from permanent cache
    resolved_cache = cache.get(RESOLUTION_CACHE_KEY, ttl_hours=-1) or {}

    # Build name index from all known tracks
    name_index = _build_name_index(raw)
    print(f"  Name index: {len(name_index)} known artist+track combos")

    # Get unique combos from streaming history (skip entries < 30s)
    unique_combos = {}
    for entry in raw.streaming_history:
        if entry.get("msPlayed", 0) < 30000:
            continue
        key = (entry.get("artistName", ""), entry.get("trackName", ""))
        if key not in unique_combos:
            unique_combos[key] = None

    print(f"  Unique combos to resolve: {len(unique_combos)} (after filtering skips)")

    # Phase 1: Exact match
    exact = 0
    for (artist, track) in unique_combos:
        cache_key = f"{artist}|||{track}"
        if cache_key in resolved_cache:
            unique_combos[(artist, track)] = resolved_cache[cache_key]
            continue
        key = (artist.lower(), track.lower())
        if key in name_index:
            unique_combos[(artist, track)] = name_index[key]
            resolved_cache[cache_key] = name_index[key]
            exact += 1
    print(f"  Phase 1 (exact match): {exact} resolved")

    # Phase 2: Fuzzy match
    fuzzy = 0
    unresolved = [(a, t) for (a, t), tid in unique_combos.items() if tid is None]
    for artist, track in unresolved:
        cache_key = f"{artist}|||{track}"
        tid = _fuzzy_match(artist, track, name_index)
        if tid:
            unique_combos[(artist, track)] = tid
            resolved_cache[cache_key] = tid
            fuzzy += 1
    print(f"  Phase 2 (fuzzy match): {fuzzy} resolved")

    # Phase 3: Search API
    search_resolved = 0
    if not skip_search:
        still_unresolved = [(a, t) for (a, t), tid in unique_combos.items() if tid is None]
        if still_unresolved:
            print(f"  Phase 3 (search API): {len(still_unresolved)} to resolve...")
            for i, (artist, track) in enumerate(still_unresolved):
                if (i + 1) % 100 == 0:
                    print(f"    ...{i + 1}/{len(still_unresolved)}")
                    cache.set(RESOLUTION_CACHE_KEY, resolved_cache)  # checkpoint
                cache_key = f"{artist}|||{track}"
                try:
                    tid = client.search_track(artist, track)
                except QuotaExceeded:
                    cache.set(RESOLUTION_CACHE_KEY, resolved_cache)
                    print(f"  Phase 3 (search API): {search_resolved} resolved before quota hit — progress saved, re-run tomorrow to continue")
                    break
                if tid:
                    unique_combos[(artist, track)] = tid
                    resolved_cache[cache_key] = tid
                    search_resolved += 1
                else:
                    resolved_cache[cache_key] = None  # mark as tried
        print(f"  Phase 3 (search API): {search_resolved} resolved")
    else:
        print("  Phase 3 (search API): skipped")

    # Save resolution cache
    cache.set(RESOLUTION_CACHE_KEY, resolved_cache)

    # Build resolved entries
    entries = []
    total_resolved = 0
    total_unresolved = 0
    total_skips = 0
    total_full = 0

    for entry in raw.streaming_history:
        artist = entry.get("artistName", "")
        track = entry.get("trackName", "")
        ms = entry.get("msPlayed", 0)
        is_skip = ms < 30000

        if is_skip:
            total_skips += 1
            tid = None
            method = "skip"
        else:
            tid = unique_combos.get((artist, track))
            if tid:
                total_resolved += 1
                cache_key = f"{artist}|||{track}"
                # Determine method
                if (artist.lower(), track.lower()) in name_index:
                    method = "exact_match"
                else:
                    method = "fuzzy_or_search"
            else:
                total_unresolved += 1
                method = "unresolved"
            total_full += 1

        entries.append({
            "end_time": entry.get("endTime", ""),
            "track_id": tid,
            "artist_name": artist,
            "track_name": track,
            "ms_played": ms,
            "is_skip": is_skip,
            "resolution_method": method,
        })

    stats = {
        "total_entries": len(raw.streaming_history),
        "resolved": total_resolved,
        "unresolved": total_unresolved,
        "skips": total_skips,
        "full_listens": total_full,
    }
    print(f"  Resolution stats: {stats}")

    # Save failures for review
    failures = [
        {"artist": a, "track": t}
        for (a, t), tid in unique_combos.items()
        if tid is None
    ]
    output_dir = Path(__file__).resolve().parent.parent / "data" / "normalized"
    output_dir.mkdir(parents=True, exist_ok=True)
    with open(output_dir / "resolve_failures.json", "w", encoding="utf-8") as f:
        json.dump(failures, f, indent=2)
    if failures:
        print(f"  {len(failures)} unresolved combos saved to data/normalized/resolve_failures.json")

    return {"entries": entries, "stats": stats}
