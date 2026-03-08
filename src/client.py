"""Spotify Web API client with rate limiting and pagination."""

import time
import requests


class QuotaExceeded(Exception):
    """Raised when Spotify returns a Retry-After longer than 60s (daily quota hit)."""
    def __init__(self, retry_after):
        self.retry_after = retry_after
        super().__init__(f"Spotify quota exceeded. Retry after {retry_after}s.")


class SpotifyClient:
    BASE = "https://api.spotify.com/v1"

    def __init__(self, access_token):
        self.session = requests.Session()
        self.session.headers["Authorization"] = f"Bearer {access_token}"
        self._last_request = 0
        self._blocked = set()  # URL prefixes known to be 403'd this session

    # -- rate limiting / retries -------------------------------------------

    def _throttle(self, delay=0.1):
        elapsed = time.time() - self._last_request
        if elapsed < delay:
            time.sleep(delay - elapsed)

    def _prefix(self, url):
        """Return the endpoint path without ID or query params (for circuit breaker)."""
        path = url.split("?")[0].replace(self.BASE, "")
        # Normalize: /playlists/ABC123/tracks -> /playlists/{id}/tracks
        parts = path.strip("/").split("/")
        normalized = []
        for p in parts:
            normalized.append("{id}" if len(p) > 10 and p.replace("-", "").isalnum() else p)
        return "/" + "/".join(normalized)

    def _get(self, url, params=None, delay=0.1, silent_403=False):
        # Circuit breaker: skip if this endpoint prefix is known to be blocked
        prefix = self._prefix(url)
        if prefix in self._blocked:
            return {"_forbidden": True}

        self._throttle(delay)
        resp = self.session.get(url, params=params)
        self._last_request = time.time()
        if resp.status_code == 429:
            retry_after = int(resp.headers.get("Retry-After", 5))
            if retry_after > 60:
                print(f"  ⚠ Rate limit quota exceeded (Retry-After: {retry_after}s). Stopping search.")
                raise QuotaExceeded(retry_after)
            print(f"  Rate limited, waiting {retry_after}s...")
            time.sleep(retry_after)
            return self._get(url, params=params, delay=delay, silent_403=silent_403)
        if resp.status_code == 403:
            self._blocked.add(prefix)  # remember this prefix is blocked
            if not silent_403:
                label = url.split("?")[0].replace(self.BASE, "")
                print(f"  ⚠ 403 Forbidden: {label}")
            return {"_forbidden": True}
        if resp.status_code != 200:
            print(f"  API error {resp.status_code}: {resp.text[:200]}")
            return None
        return resp.json()

    def _paginate(self, url, params=None, limit_key="items", silent_403=False):
        """Follow Spotify pagination and collect all items."""
        items = []
        while url:
            data = self._get(url, params=params, silent_403=silent_403)
            if not data or data.get("_forbidden"):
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
        """Get all tracks from a playlist via the dedicated tracks endpoint."""
        return self._paginate(f"{self.BASE}/playlists/{playlist_id}/tracks?limit=100")

    def get_top_tracks(self, time_range="medium_term", limit=50):
        """Get user's top tracks for a time range."""
        data = self._get(f"{self.BASE}/me/top/tracks", {"time_range": time_range, "limit": limit})
        if not data or data.get("_forbidden"):
            return []
        return data.get("items", [])

    def get_top_artists(self, time_range="medium_term", limit=50):
        """Get user's top artists (with genres) for a time range."""
        data = self._get(f"{self.BASE}/me/top/artists", {"time_range": time_range, "limit": limit})
        if not data or data.get("_forbidden"):
            return []
        return data.get("items", [])

    def get_saved_tracks(self):
        """Get all user's saved/liked tracks."""
        return self._paginate(f"{self.BASE}/me/tracks?limit=50")

    def get_recently_played(self, limit=50):
        """Get recently played tracks."""
        data = self._get(f"{self.BASE}/me/player/recently-played", {"limit": limit})
        if not data or data.get("_forbidden"):
            return []
        return data.get("items", [])

    def get_tracks_batch(self, track_ids):
        """Fetch full track metadata for a list of IDs, batched by 50.

        Uses /v1/tracks (catalog endpoint, not the deprecated audio-features).
        Returns list of track objects.
        """
        if not track_ids:
            return []

        all_tracks = []
        for i in range(0, len(track_ids), 50):
            batch = track_ids[i : i + 50]
            data = self._get(f"{self.BASE}/tracks", {"ids": ",".join(batch)})
            if not data or data.get("_forbidden"):
                if data and data.get("_forbidden"):
                    print("  ⚠ /v1/tracks also restricted — will use export metadata only")
                break
            all_tracks.extend(t for t in data.get("tracks", []) if t)
        return all_tracks

    def get_audio_features(self, track_ids):
        """Get audio features for tracks, batched by 100. Returns [] on 403."""
        if not track_ids:
            return []
        # Test with first batch only to detect 403, then bail quietly
        first_batch = track_ids[:100]
        data = self._get(
            f"{self.BASE}/audio-features",
            {"ids": ",".join(first_batch)},
            silent_403=True,
        )
        if not data or data.get("_forbidden"):
            print("  ⚠ Audio features endpoint restricted (403). Skipping.")
            return []

        all_features = [f for f in data.get("audio_features", []) if f]
        for i in range(100, len(track_ids), 100):
            batch = track_ids[i : i + 100]
            data = self._get(
                f"{self.BASE}/audio-features",
                {"ids": ",".join(batch)},
                silent_403=True,
            )
            if not data or data.get("_forbidden"):
                break
            all_features.extend(f for f in data.get("audio_features", []) if f)
        return all_features

    def get_artists(self, artist_ids):
        """Get artist details (genres, popularity) batched by 50. Returns [] on 403."""
        if not artist_ids:
            return []
        # Test with first batch only to detect 403
        first_batch = artist_ids[:50]
        data = self._get(
            f"{self.BASE}/artists",
            {"ids": ",".join(first_batch)},
            silent_403=True,
        )
        if not data or data.get("_forbidden"):
            print("  ⚠ Artists endpoint restricted (403). Using top artists instead.")
            return []

        all_artists = [a for a in data.get("artists", []) if a]
        for i in range(50, len(artist_ids), 50):
            batch = artist_ids[i : i + 50]
            data = self._get(
                f"{self.BASE}/artists",
                {"ids": ",".join(batch)},
                silent_403=True,
            )
            if not data or data.get("_forbidden"):
                break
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
        if not data or data.get("_forbidden"):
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
