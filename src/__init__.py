"""Spotify Taste Profiler — normalize Spotify data into AI-ready taste profiles."""

import argparse
import sys

from .auth import get_access_token
from .cache import CacheManager
from .client import SpotifyClient
from .extract import extract_api_data, load_export_files, enrich_export_tracks, RawData
from .resolve import resolve_streaming_history
from .normalize import normalize
from .profile import build_profile


def run_all(force_refresh=False, skip_resolve=False):
    """Run the complete pipeline: extract -> resolve -> normalize -> profile."""
    print("=== Spotify Taste Profiler ===\n")

    # Auth
    print("[1/5] Authenticating...")
    token = get_access_token()
    client = SpotifyClient(token)
    cache = CacheManager()
    print("  Authenticated!\n")

    # Extract
    print("[2/5] Extracting data...")
    raw = extract_api_data(client, cache, force=force_refresh)
    load_export_files(raw)
    enrich_export_tracks(raw, client, cache, force=force_refresh)
    print()

    # Resolve streaming history
    print("[3/5] Resolving streaming history...")
    resolved = resolve_streaming_history(raw, client, cache, skip_search=skip_resolve)
    print()

    # Normalize
    print("[4/5] Normalizing...")
    tracks, artists, playlists = normalize(raw, resolved)
    print()

    # Profile
    print("[5/5] Building taste profile...")
    profile = build_profile(tracks, artists, raw, resolved)
    print()

    print("=== Done! ===")
    print(f"  Tracks:  {len(tracks)}")
    print(f"  Artists: {len(artists)}")
    print(f"  Profile: data/output/music_taste_profile.json")
    print(f"  Profile: data/output/music_taste_profile.md")

    return profile


def main():
    parser = argparse.ArgumentParser(description="Spotify Taste Profiler")
    parser.add_argument(
        "--force-refresh",
        action="store_true",
        help="Bypass all cache and re-fetch from API",
    )
    parser.add_argument(
        "--skip-resolve",
        action="store_true",
        help="Skip Search API resolution of streaming history (faster, less complete)",
    )
    args = parser.parse_args()
    run_all(force_refresh=args.force_refresh, skip_resolve=args.skip_resolve)


if __name__ == "__main__":
    main()
