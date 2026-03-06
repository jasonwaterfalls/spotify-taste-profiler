"""Spotify Web API client with rate limiting and pagination."""

import time
import requests


class SpotifyClient:
    BASE = "https://api.spotify.com/v1"

    def __init__(self, access_token):
        self.session = requests.Session()
        self.session.headers["Authorization"] = f"Bearer {access_token}"
        self._last_request = 0

    # -- rate limiting / retries -------------------------------------------

    def _throttle(self, delay=0.1):
        elapsed = time.time() - self._last_request
        if elapsed < delay:
            time.sleep(delay - elapsed)

    def _get(self, url, params=None, delay=0.1):
        self._throttle(delay)
        resp = self.session.get(url, params=params)
        self._last_request = time.time()
        if resp.status_code == 429:
            retry_after = int(resp.headers.get("Retry-After", 5))
            print(f"  Rate limited, waiting {retry_after}s...")
            time.sleep(retry_after)
            return self._get(url, params=params, delay=delay)
        if resp.status_code != 200:
            print(f"  API error {resp.status_code}: {resp.text[:200]}")
            return None
        return resp.json()

    def _paginate(self, url, params=None, limit_key="items"):
        """Follow Spotify pagination and collect all items."""
        items = []
        while url:
            data = self._get(url, params=params)
            if not data:
                break
            items.extend(data.get(limit_key, []))
            url = data.get("next")
            params = None  # next URL includes params
        return items

    # -- endpoints ----------------------------------------------------------

    def get_playlists(self):
        """Get all user playlists."""
        return self._paginate(f"{self.BASE}/me/playlists?limit=50")

    def get_playlist_tracks(self, playlist_id):
        """Get all tracks from a playlist."""
        data = self._get(f"{self.BASE}/playlists/{playlist_id}")
        if not data:
            return []
        paging = data.get("tracks", {})
        items = paging.get("items", [])
        next_url = paging.get("next")
        while next_url:
            page = self._get(next_url)
            if not page:
                break
            items.extend(page.get("items", []))
            next_url = page.get("next")
        return items

    def get_top_tracks(self, time_range="medium_term", limit=50):
        """Get user's top tracks for a time range."""
        data = self._get(f"{self.BASE}/me/top/tracks", {"time_range": time_range, "limit": limit})
        return data.get("items", []) if data else []

    def get_saved_tracks(self):
        """Get all user's saved/liked tracks."""
        return self._paginate(f"{self.BASE}/me/tracks?limit=50")

    def get_recently_played(self, limit=50):
        """Get recently played tracks."""
        data = self._get(f"{self.BASE}/me/player/recently-played", {"limit": limit})
        return data.get("items", []) if data else []

    def get_audio_features(self, track_ids):
        """Get audio features for tracks, batched by 100."""
        all_features = []
        for i in range(0, len(track_ids), 100):
            batch = track_ids[i : i + 100]
            data = self._get(
                f"{self.BASE}/audio-features",
                {"ids": ",".join(batch)},
            )
            if data:
                features = data.get("audio_features", [])
                all_features.extend(f for f in features if f)
        return all_features

    def get_artists(self, artist_ids):
        """Get artist details (genres, popularity) batched by 50."""
        all_artists = []
        for i in range(0, len(artist_ids), 50):
            batch = artist_ids[i : i + 50]
            data = self._get(
                f"{self.BASE}/artists",
                {"ids": ",".join(batch)},
            )
            if data:
                all_artists.extend(a for a in data.get("artists", []) if a)
        return all_artists

    def search_track(self, artist_name, track_name):
        """Search for a track and return its ID if found with confidence."""
        query = f"artist:{artist_name} track:{track_name}"
        data = self._get(
            f"{self.BASE}/search",
            {"q": query, "type": "track", "limit": 1},
            delay=0.5,
        )
        if not data:
            return None
        items = data.get("tracks", {}).get("items", [])
        if not items:
            return None

        result = items[0]
        result_artists = [a["name"].lower() for a in result.get("artists", [])]
        if artist_name.lower() in result_artists or any(
            artist_name.lower() in a for a in result_artists
        ):
            return result["id"]
        return None
