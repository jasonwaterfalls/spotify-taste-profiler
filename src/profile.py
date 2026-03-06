"""Generate AI-ready music taste profile from normalized data."""

import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

OUTPUT_DIR = Path(__file__).resolve().parent.parent / "data" / "output"


def _shannon_entropy(counter, total):
    """Compute normalized Shannon entropy (0-1) from a Counter."""
    if total == 0 or len(counter) <= 1:
        return 0.0
    entropy = 0.0
    for count in counter.values():
        if count > 0:
            p = count / total
            entropy -= p * math.log2(p)
    max_entropy = math.log2(len(counter))
    return entropy / max_entropy if max_entropy > 0 else 0.0


def _bucket(value, low, mid_low, mid_high):
    """Bucket a 0-1 value into low/mid/high."""
    if value <= low:
        return "low"
    elif value <= mid_low:
        return "mid"
    return "high"


def build_profile(tracks, artists, raw, resolved_history):
    """Build the complete music taste profile."""
    profile = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "profile_version": "1.0",
    }

    # -- User overview --
    wrapped = raw.wrapped
    total_ms = sum(t["streaming_stats"]["total_ms_played"] for t in tracks.values())
    profile["user"] = {
        "display_name": "Griffen",
        "total_listening_hours": round(total_ms / 3_600_000, 1),
        "total_unique_tracks": len(tracks),
        "total_unique_artists": len(artists),
    }

    # -- Genre profile --
    genre_counter = Counter()
    genre_stream_counter = Counter()
    genre_track_genres = defaultdict(set)  # parent_genre -> set of raw genres

    for aid, artist in artists.items():
        for pg in artist.get("primary_genres", []):
            genre_counter[pg] += artist["track_count"]
            genre_stream_counter[pg] += artist["total_streams"]
        for rg in artist.get("genres", []):
            for pg in artist.get("primary_genres", []):
                genre_track_genres[pg].add(rg)

    total_genre_tracks = sum(genre_counter.values())
    primary_genres = []
    for genre, count in genre_counter.most_common(15):
        primary_genres.append({
            "genre": genre,
            "weight": round(count / total_genre_tracks, 3) if total_genre_tracks else 0,
            "track_count": count,
            "stream_count": genre_stream_counter[genre],
            "sub_genres": sorted(genre_track_genres.get(genre, set()))[:10],
        })

    # Genre co-occurrence on same tracks
    genre_pairs = Counter()
    for tid, track in tracks.items():
        track_genres = set()
        for aid in track["artist_ids"]:
            if aid in artists:
                track_genres.update(artists[aid].get("primary_genres", []))
        genre_list = sorted(track_genres)
        for i in range(len(genre_list)):
            for j in range(i + 1, len(genre_list)):
                genre_pairs[(genre_list[i], genre_list[j])] += 1

    genre_combinations = [
        {"pair": list(pair), "count": count}
        for pair, count in genre_pairs.most_common(10)
    ]

    profile["genre_profile"] = {
        "primary_genres": primary_genres,
        "genre_diversity_score": round(_shannon_entropy(genre_counter, total_genre_tracks), 3),
        "genre_combinations": genre_combinations,
        "inferred_interests": [t for t in raw.inferences if "music" in t or "interest" in t][:20],
    }

    # -- Audio profile --
    feature_fields = [
        "danceability", "energy", "valence", "acousticness",
        "instrumentalness", "speechiness", "liveness", "tempo", "loudness",
    ]
    feature_sums = defaultdict(float)
    feature_counts = defaultdict(int)
    feature_values = defaultdict(list)

    for tid, track in tracks.items():
        af = track.get("audio_features")
        if not af:
            continue
        for field in feature_fields:
            val = af.get(field)
            if val is not None:
                feature_sums[field] += val
                feature_counts[field] += 1
                feature_values[field].append(val)

    averages = {}
    for field in feature_fields:
        if feature_counts[field]:
            averages[field] = round(feature_sums[field] / feature_counts[field], 3)

    # Distributions for 0-1 range features
    distributions = {}
    for field in ["energy", "valence", "acousticness", "danceability", "instrumentalness"]:
        vals = feature_values.get(field, [])
        if not vals:
            continue
        low = sum(1 for v in vals if v < 0.33) / len(vals)
        mid = sum(1 for v in vals if 0.33 <= v < 0.66) / len(vals)
        high = sum(1 for v in vals if v >= 0.66) / len(vals)
        distributions[field] = {
            "low_0_0.33": round(low, 3),
            "mid_0.33_0.66": round(mid, 3),
            "high_0.66_1.0": round(high, 3),
        }

    # Tempo distribution
    tempos = feature_values.get("tempo", [])
    if tempos:
        slow = sum(1 for t in tempos if t < 100) / len(tempos)
        moderate = sum(1 for t in tempos if 100 <= t < 130) / len(tempos)
        fast = sum(1 for t in tempos if t >= 130) / len(tempos)
        tempo_dist = {
            "slow_under_100": round(slow, 3),
            "moderate_100_130": round(moderate, 3),
            "fast_over_130": round(fast, 3),
        }
    else:
        tempo_dist = {}

    tracks_with_features = sum(1 for t in tracks.values() if t.get("audio_features"))
    profile["audio_profile"] = {
        "averages": averages,
        "distributions": distributions,
        "tempo_distribution": tempo_dist,
        "coverage": f"{tracks_with_features}/{len(tracks)} tracks",
    }

    # -- Era profile --
    decade_counter = Counter()
    year_counter = Counter()
    for tid, track in tracks.items():
        decade = track.get("release_decade", "unknown")
        decade_counter[decade] += 1
        year = track.get("release_year")
        if year:
            year_counter[year] += 1

    total_era = sum(decade_counter.values())
    decade_dist = {
        d: round(c / total_era, 3)
        for d, c in sorted(decade_counter.items())
        if d != "unknown"
    }

    # Peak discovery years (years with most tracks)
    peak_years = [y for y, _ in year_counter.most_common(5)]

    profile["era_profile"] = {
        "decade_distribution": decade_dist,
        "peak_years": sorted(peak_years),
        "era_preference": _infer_era_preference(decade_dist),
    }

    # -- Listening patterns --
    history_entries = resolved_history.get("entries", [])
    total_entries = len(history_entries)
    skips = sum(1 for e in history_entries if e.get("is_skip"))
    skip_rate = round(skips / total_entries, 3) if total_entries else 0

    play_counts = Counter()
    for e in history_entries:
        if e.get("track_id") and not e.get("is_skip"):
            play_counts[e["track_id"]] += 1

    repeat_tracks = sum(1 for c in play_counts.values() if c >= 3)
    unique_played = len(play_counts)
    repeat_ratio = round(repeat_tracks / unique_played, 3) if unique_played else 0

    top_repeated = []
    for tid, count in play_counts.most_common(15):
        if tid in tracks:
            top_repeated.append({
                "track": tracks[tid]["name"],
                "artist": ", ".join(tracks[tid]["artist_names"]),
                "plays": count,
            })

    profile["listening_patterns"] = {
        "skip_rate": skip_rate,
        "repeat_listen_ratio": repeat_ratio,
        "top_repeated_tracks": top_repeated,
        "total_streaming_entries": total_entries,
        "search_query_count": len(raw.search_queries),
    }

    # -- Artist profile --
    top_by_streams = sorted(
        artists.values(),
        key=lambda a: a.get("total_ms_streamed", 0),
        reverse=True,
    )[:20]
    top_by_tracks = sorted(
        artists.values(),
        key=lambda a: a.get("track_count", 0),
        reverse=True,
    )[:20]

    profile["artist_profile"] = {
        "top_artists_by_listening_time": [
            {
                "name": a["name"],
                "hours": round(a["total_ms_streamed"] / 3_600_000, 1),
                "genres": a.get("primary_genres", []),
            }
            for a in top_by_streams
        ],
        "top_artists_by_track_count": [
            {"name": a["name"], "tracks": a["track_count"], "genres": a.get("primary_genres", [])}
            for a in top_by_tracks
        ],
        "artist_diversity_score": round(
            _shannon_entropy(
                Counter({a["artist_id"]: a["total_streams"] for a in artists.values() if a["total_streams"]}),
                sum(a["total_streams"] for a in artists.values()),
            ),
            3,
        ),
        "followed_artists_count": sum(1 for a in artists.values() if a.get("is_followed")),
    }

    # -- Playlist character --
    own_playlists = [
        p for p in raw.playlists
        if p and (p.get("owner") or {}).get("display_name", "").lower() == "griffen"
    ]
    profile["playlist_character"] = {
        "total_playlists": len(raw.playlists),
        "own_playlists": len(own_playlists),
        "avg_playlist_size": round(
            sum((p.get("tracks") or {}).get("total", 0) for p in raw.playlists if p) / max(len(raw.playlists), 1)
        ),
        "existing_prompts": [raw.user_prompts.get("message")] if raw.user_prompts.get("message") else [],
    }

    # -- Taste summary --
    profile["taste_summary"] = _build_taste_summary(profile, averages, distributions)

    # -- Write output --
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    with open(OUTPUT_DIR / "music_taste_profile.json", "w", encoding="utf-8") as f:
        json.dump(profile, f, indent=2)
    print(f"  Written: data/output/music_taste_profile.json")

    md = _render_markdown(profile)
    with open(OUTPUT_DIR / "music_taste_profile.md", "w", encoding="utf-8") as f:
        f.write(md)
    print(f"  Written: data/output/music_taste_profile.md")

    return profile


def _infer_era_preference(decade_dist):
    """Describe the user's era preference from decade distribution."""
    top = sorted(decade_dist.items(), key=lambda x: x[1], reverse=True)
    if not top:
        return "unknown"
    parts = [d for d, w in top if w >= 0.15]
    if len(parts) == 1:
        return f"primarily {parts[0]}"
    return f"{' and '.join(parts)}"


def _build_taste_summary(profile, averages, distributions):
    """Generate rule-based taste summary from computed data."""
    genres = profile.get("genre_profile", {}).get("primary_genres", [])
    top_genres = [g["genre"] for g in genres[:3]]

    # Energy preference
    energy_avg = averages.get("energy", 0.5)
    if energy_avg > 0.7:
        energy_pref = "high-energy"
    elif energy_avg > 0.5:
        energy_pref = "moderate-to-high energy"
    elif energy_avg > 0.3:
        energy_pref = "moderate energy"
    else:
        energy_pref = "low-energy, atmospheric"

    # Mood preference (valence)
    valence_avg = averages.get("valence", 0.5)
    if valence_avg > 0.6:
        mood_pref = "upbeat and positive"
    elif valence_avg > 0.4:
        mood_pref = "balanced mood with melancholic leanings"
    elif valence_avg > 0.25:
        mood_pref = "melancholic and introspective"
    else:
        mood_pref = "dark and brooding"

    # Acousticness
    acoustic_avg = averages.get("acousticness", 0.5)
    if acoustic_avg > 0.6:
        prod_pref = "acoustic and organic production"
    elif acoustic_avg > 0.3:
        prod_pref = "blend of organic and electronic production"
    else:
        prod_pref = "heavily produced, electronic-leaning"

    # Tempo
    tempo_avg = averages.get("tempo", 120)
    if tempo_avg > 140:
        tempo_pref = f"fast (~{int(tempo_avg)} BPM)"
    elif tempo_avg > 115:
        tempo_pref = f"moderate (~{int(tempo_avg)} BPM)"
    else:
        tempo_pref = f"slow to moderate (~{int(tempo_avg)} BPM)"

    one_liner = f"{'/'.join(top_genres)} foundation with {energy_pref}, favoring {mood_pref} and {prod_pref}."

    # Key descriptors from existing prompt + data
    descriptors = []
    if acoustic_avg > 0.2 and acoustic_avg < 0.6:
        descriptors.append("organic-to-electronic dynamic range")
    energy_dist = distributions.get("energy", {})
    if energy_dist.get("low_0_0.33", 0) > 0.1 and energy_dist.get("high_0.66_1.0", 0) > 0.3:
        descriptors.append("sparse-to-dense dynamic builds")
    if averages.get("instrumentalness", 0) > 0.05:
        descriptors.append("appreciates instrumental passages")
    if valence_avg < 0.5:
        descriptors.append("emotionally resonant, melancholic tonality")
    if "indie" in top_genres or "folk" in top_genres:
        descriptors.append("raw, emotive vocal storytelling")
    if "electronic" in top_genres:
        descriptors.append("electronic edge and modern production")

    return {
        "one_liner": one_liner,
        "key_descriptors": descriptors,
        "sonic_signature": {
            "energy_preference": energy_pref,
            "mood_preference": mood_pref,
            "production_preference": prod_pref,
            "tempo_preference": tempo_pref,
        },
    }


def _render_markdown(profile):
    """Render the profile as a markdown document."""
    lines = []
    lines.append("# Music Taste Profile")
    lines.append(f"*Generated: {profile['generated_at']}*\n")

    # Summary
    ts = profile.get("taste_summary", {})
    lines.append("## Sonic Identity")
    lines.append(f"**{ts.get('one_liner', '')}**\n")
    sig = ts.get("sonic_signature", {})
    for k, v in sig.items():
        lines.append(f"- **{k.replace('_', ' ').title()}**: {v}")
    lines.append("")

    if ts.get("key_descriptors"):
        lines.append("### Key Descriptors")
        for d in ts["key_descriptors"]:
            lines.append(f"- {d}")
        lines.append("")

    # Genre DNA
    gp = profile.get("genre_profile", {})
    lines.append("## Genre DNA")
    lines.append(f"Diversity score: {gp.get('genre_diversity_score', 'N/A')}\n")
    for g in gp.get("primary_genres", [])[:10]:
        pct = round(g["weight"] * 100, 1)
        lines.append(f"- **{g['genre']}** ({pct}%) - {g['track_count']} tracks, {g['stream_count']} streams")
        if g.get("sub_genres"):
            lines.append(f"  - Sub-genres: {', '.join(g['sub_genres'][:5])}")
    lines.append("")

    if gp.get("genre_combinations"):
        lines.append("### Genre Crossovers")
        for gc in gp["genre_combinations"][:5]:
            lines.append(f"- {gc['pair'][0]} + {gc['pair'][1]}: {gc['count']} tracks")
        lines.append("")

    # Audio fingerprint
    ap = profile.get("audio_profile", {})
    lines.append("## Audio Fingerprint")
    lines.append(f"Coverage: {ap.get('coverage', 'N/A')}\n")
    if ap.get("averages"):
        lines.append("| Feature | Average |")
        lines.append("|---------|---------|")
        for k, v in ap["averages"].items():
            lines.append(f"| {k} | {v} |")
    lines.append("")

    # Era
    ep = profile.get("era_profile", {})
    lines.append("## Era Profile")
    lines.append(f"Preference: {ep.get('era_preference', 'N/A')}\n")
    for d, w in ep.get("decade_distribution", {}).items():
        lines.append(f"- {d}: {round(w * 100, 1)}%")
    if ep.get("peak_years"):
        lines.append(f"\nPeak years: {', '.join(str(y) for y in ep['peak_years'])}")
    lines.append("")

    # Listening patterns
    lp = profile.get("listening_patterns", {})
    lines.append("## Listening Patterns")
    lines.append(f"- Skip rate: {lp.get('skip_rate', 'N/A')}")
    lines.append(f"- Repeat listen ratio: {lp.get('repeat_listen_ratio', 'N/A')}")
    lines.append(f"- Total streaming entries: {lp.get('total_streaming_entries', 'N/A')}")
    lines.append("")
    if lp.get("top_repeated_tracks"):
        lines.append("### Most Replayed")
        for t in lp["top_repeated_tracks"][:10]:
            lines.append(f"- {t['track']} — {t['artist']} ({t['plays']} plays)")
    lines.append("")

    # Top artists
    ap2 = profile.get("artist_profile", {})
    lines.append("## Top Artists")
    lines.append(f"Artist diversity: {ap2.get('artist_diversity_score', 'N/A')}\n")
    lines.append("### By Listening Time")
    for a in ap2.get("top_artists_by_listening_time", [])[:10]:
        genres = ", ".join(a.get("genres", []))
        lines.append(f"- **{a['name']}** ({a['hours']}h) [{genres}]")
    lines.append("")

    # Existing prompts
    pc = profile.get("playlist_character", {})
    if pc.get("existing_prompts"):
        lines.append("## Existing Prompted Playlist Prompts")
        for p in pc["existing_prompts"]:
            lines.append(f"> {p}")
    lines.append("")

    # For AI section
    lines.append("---")
    lines.append("## For AI Playlist Generation")
    lines.append("Use the sonic signature, genre DNA, and audio fingerprint above to craft ")
    lines.append("Prompted Playlist prompts. Key points for prompt optimization:\n")
    lines.append(f"- Primary genre palette: {', '.join(g['genre'] for g in gp.get('primary_genres', [])[:5])}")
    if sig:
        lines.append(f"- Energy: {sig.get('energy_preference', '')}")
        lines.append(f"- Mood: {sig.get('mood_preference', '')}")
        lines.append(f"- Production: {sig.get('production_preference', '')}")
        lines.append(f"- Tempo: {sig.get('tempo_preference', '')}")
    if ts.get("key_descriptors"):
        lines.append(f"- Sonic descriptors: {'; '.join(ts['key_descriptors'])}")
    lines.append("")

    return "\n".join(lines)
