"""JSON file-based caching for Spotify API responses."""

import json
import os
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "raw" / "api"


class CacheManager:
    def __init__(self, cache_dir=None):
        self.cache_dir = Path(cache_dir) if cache_dir else DEFAULT_CACHE_DIR
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    def _path(self, key):
        safe_key = key.replace("/", "_").replace("\\", "_")
        return self.cache_dir / f"{safe_key}.json"

    def get(self, key, ttl_hours=24):
        """Return cached data if it exists and hasn't expired, else None."""
        path = self._path(key)
        if not path.exists():
            return None
        try:
            with open(path, encoding="utf-8") as f:
                entry = json.load(f)
        except (json.JSONDecodeError, OSError):
            return None

        if ttl_hours <= 0:
            return entry.get("data")

        fetched_at = entry.get("fetched_at")
        if not fetched_at:
            return None

        fetched = datetime.fromisoformat(fetched_at)
        age_hours = (datetime.now(timezone.utc) - fetched).total_seconds() / 3600
        if age_hours > ttl_hours:
            return None

        return entry.get("data")

    def set(self, key, data):
        """Store data with a timestamp."""
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "data": data,
        }
        with open(path, "w", encoding="utf-8") as f:
            json.dump(entry, f, indent=2, default=str)

    def has_fresh(self, key, ttl_hours=24):
        """Check if a fresh cache entry exists without loading it."""
        return self.get(key, ttl_hours) is not None

    def clear(self, key=None):
        """Clear a specific cache entry or all entries."""
        if key:
            path = self._path(key)
            if path.exists():
                os.remove(path)
        else:
            for f in self.cache_dir.glob("*.json"):
                os.remove(f)
