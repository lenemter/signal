from __future__ import annotations

import hashlib
from dataclasses import dataclass

from app.schemas.music import TrackRead
from services.recommendations.candidates import CandidateSource, CandidateTrack
from services.recommendations.profile import (
    UserTasteProfile,
    normalize_text,
    split_artists,
)

SOURCE_WEIGHTS: dict[CandidateSource, float] = {
    CandidateSource.SIMILAR_TRACK: 2.5,
    CandidateSource.CO_OCCURRENCE: 2.0,
    CandidateSource.ARTIST_SEARCH: 1.7,
    CandidateSource.PERSONAL_FEED: 1.3,
}

MAX_TRACKS_PER_ARTIST = 2
ANCHOR_RATIO = 0.25


@dataclass(slots=True)
class _ScoredTrack:
    track: TrackRead
    score: float
    is_new: bool


def _seed_jitter(seed: str, key: str) -> float:
    """Deterministic [0.0, 0.8] pseudo-random jitter for a given seed and track key."""
    digest = hashlib.sha256(f"{seed}:{key}".encode()).digest()
    val = int.from_bytes(digest[:4], "big") / 0xFFFFFFFF
    return val * 0.8


def _primary_artist_norm(track: TrackRead) -> str:
    parts = split_artists(track.artist)
    if parts:
        return normalize_text(parts[0])
    return normalize_text(track.artist)


def _content_key(track: TrackRead) -> tuple[str, str]:
    return (_primary_artist_norm(track), normalize_text(track.title))


def _diversify_select(
    scored: list[_ScoredTrack],
    limit: int,
    *,
    artist_counts: dict[str, int] | None = None,
) -> list[TrackRead]:
    """Select top tracks while capping per-artist count and avoiding back-to-back repeats."""
    remaining = sorted(scored, key=lambda s: s.score, reverse=True)
    selected: list[TrackRead] = []
    counts = artist_counts if artist_counts is not None else {}
    last_artist: str | None = None

    while remaining and len(selected) < limit:
        picked_idx: int | None = None
        for idx, item in enumerate(remaining):
            art = _primary_artist_norm(item.track)
            if art and counts.get(art, 0) >= MAX_TRACKS_PER_ARTIST:
                continue
            if art and art == last_artist:
                continue
            picked_idx = idx
            break

        if picked_idx is None:
            # Relax back-to-back constraint if only same-artist tracks remain
            for idx, item in enumerate(remaining):
                art = _primary_artist_norm(item.track)
                if art and counts.get(art, 0) >= MAX_TRACKS_PER_ARTIST:
                    continue
                picked_idx = idx
                break

        if picked_idx is None:
            break

        chosen = remaining.pop(picked_idx)
        art = _primary_artist_norm(chosen.track)
        if art:
            counts[art] = counts.get(art, 0) + 1
            last_artist = art
        selected.append(chosen.track)

    return selected


def rank_and_mix(
    candidates: list[CandidateTrack],
    profile: UserTasteProfile,
    *,
    seed: str,
    limit: int = 30,
    exclude_keys: set[tuple[str, str]] | None = None,
    include_anchors: bool = True,
) -> list[TrackRead]:
    """Deduplicate, filter, score, and diversify candidates into a wave playlist."""
    if limit <= 0:
        return []

    excluded = exclude_keys or set()
    best_by_id: dict[tuple[str, str], _ScoredTrack] = {}
    seen_content: dict[tuple[str, str], tuple[str, str]] = {}
    liked_content: set[tuple[str, str]] = {
        _content_key(tr)
        for tr in profile.fallback_pool
        if (tr.service, tr.service_id) in profile.liked_keys
    }

    for cand in candidates:
        tr = cand.track
        id_key = (tr.service, tr.service_id)
        if id_key in profile.disliked_keys or id_key in excluded:
            continue
        if id_key in profile.recent_keys or id_key in profile.liked_keys:
            continue

        c_key = _content_key(tr)
        if c_key[0] and c_key[1] and c_key in liked_content:
            continue
        if c_key in seen_content and seen_content[c_key] != id_key:
            # Already have this song from another service
            continue

        art_score = sum(
            profile.artist_weights.get(normalize_text(a), 0.0)
            for a in split_artists(tr.artist)
        )
        is_new = id_key not in profile.known_keys
        novelty_bonus = 2.0 if is_new else 0.2
        duration_penalty = -0.8 if tr.duration <= 0 else 0.0
        base = SOURCE_WEIGHTS.get(cand.source, 1.0)
        total = (
            base
            + min(art_score, 5.0) * 0.35
            + novelty_bonus
            + duration_penalty
            + cand.extra_score
            + _seed_jitter(seed, tr.track_key)
        )

        prev = best_by_id.get(id_key)
        if prev is None or total > prev.score:
            best_by_id[id_key] = _ScoredTrack(track=tr, score=total, is_new=is_new)
            if c_key[0] and c_key[1]:
                seen_content[c_key] = id_key

    discovery_scored = list(best_by_id.values())

    # Build familiar anchor pool from user's own likes/playlists/history
    anchor_scored: list[_ScoredTrack] = []
    if include_anchors and profile.fallback_pool:
        for tr in profile.fallback_pool:
            id_key = (tr.service, tr.service_id)
            if id_key in profile.disliked_keys or id_key in excluded or id_key in best_by_id:
                continue
            c_key = _content_key(tr)
            if c_key in seen_content:
                continue
            cooldown_penalty = -2.0 if id_key in profile.recent_keys else 0.5
            liked_bonus = 1.5 if id_key in profile.liked_keys else 0.0
            score = 1.0 + cooldown_penalty + liked_bonus + _seed_jitter(seed, tr.track_key)
            anchor_scored.append(_ScoredTrack(track=tr, score=score, is_new=False))
            if c_key[0] and c_key[1]:
                seen_content[c_key] = id_key

    if not discovery_scored:
        return _diversify_select(anchor_scored, limit)

    if not include_anchors or not anchor_scored:
        return _diversify_select(discovery_scored, limit)

    target_anchors = max(1, int(limit * ANCHOR_RATIO))
    target_discovery = max(1, limit - target_anchors)

    shared_artist_counts: dict[str, int] = {}
    discovery_picks = _diversify_select(
        discovery_scored,
        target_discovery,
        artist_counts=shared_artist_counts,
    )
    anchor_picks = _diversify_select(
        anchor_scored,
        limit - len(discovery_picks),
        artist_counts=shared_artist_counts,
    )

    # Interleave anchors evenly (roughly every 4th track)
    merged: list[TrackRead] = []
    d_idx = 0
    a_idx = 0
    while len(merged) < limit and (d_idx < len(discovery_picks) or a_idx < len(anchor_picks)):
        for _ in range(3):
            if d_idx < len(discovery_picks) and len(merged) < limit:
                merged.append(discovery_picks[d_idx])
                d_idx += 1
        if a_idx < len(anchor_picks) and len(merged) < limit:
            merged.append(anchor_picks[a_idx])
            a_idx += 1

    return merged
