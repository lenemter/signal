from __future__ import annotations

from unittest.mock import AsyncMock

from fastapi.testclient import TestClient

from app.schemas.music import TrackRead
from services.music.aggregator import aggregator
from services.music.dto import SearchResultDTO, Service, TrackDTO
from services.recommendations.candidates import CandidateSource, CandidateTrack
from services.recommendations.profile import UserTasteProfile
from services.recommendations.ranker import rank_and_mix


def _auth_headers(client: TestClient, email: str = "wave_user@example.com") -> dict[str, str]:
    reg = client.post(
        "/api/auth/register",
        json={"email": email, "password": "StrongPassword123!", "full_name": "Wave User"},
    )
    assert reg.status_code in (200, 201), reg.text
    tok = client.post(
        "/api/auth/token",
        data={"username": email, "password": "StrongPassword123!"},
    )
    assert tok.status_code == 200, tok.text
    return {"Authorization": f"Bearer {tok.json()['access_token']}"}


def _make_track_read(
    service: str,
    service_id: str,
    title: str,
    artist: str,
    *,
    liked: bool = False,
) -> TrackRead:
    return TrackRead(
        id=abs(hash(f"{service}:{service_id}")) % 100000 + 1,
        track_key=f"{service}:{service_id}",
        service=service,
        service_id=service_id,
        title=title,
        artist=artist,
        artists=[artist],
        source="YT",
        sources=["YT"],
        duration=200,
        duration_ms=200000,
        liked=liked,
        external_url=None,
    )


def _make_dto(service: Service, sid: str, title: str, artist: str) -> TrackDTO:
    return TrackDTO(
        service=service,
        service_id=sid,
        title=title,
        artists=(artist,),
        duration_ms=195000,
        is_playable=True,
    )


def test_recommendations_require_auth(client: TestClient):
    assert client.get("/api/recommendations/wave").status_code == 401
    assert client.get("/api/recommendations/next").status_code == 401
    assert client.get("/api/recommendations/similar/youtube/abc").status_code == 401
    assert (
        client.post(
            "/api/recommendations/feedback",
            json={"service": "youtube", "service_id": "abc", "action": "skip"},
        ).status_code
        == 401
    )


def test_rank_and_mix_filters_dedups_and_diversifies():
    profile = UserTasteProfile(
        user_id=1,
        artist_weights={"daft punk": 5.0, "justice": 3.0},
        disliked_keys={("youtube", "bad_1")},
        recent_keys={("youtube", "recent_1")},
        known_keys={("youtube", "anchor_1")},
        liked_keys={("youtube", "anchor_1")},
        fallback_pool=[
            _make_track_read("youtube", "anchor_1", "A New Error", "Moderat", liked=True),
        ],
    )

    candidates = [
        # Disliked and recent must be filtered
        CandidateTrack(_make_track_read("youtube", "bad_1", "Bad Track", "Daft Punk"), CandidateSource.SIMILAR_TRACK),
        CandidateTrack(_make_track_read("youtube", "recent_1", "Recent Track", "Daft Punk"), CandidateSource.SIMILAR_TRACK),
        # Cross-service duplicate of ("youtube", "j_1")
        CandidateTrack(_make_track_read("youtube", "j_1", "D.A.N.C.E.", "Justice"), CandidateSource.SIMILAR_TRACK),
        CandidateTrack(_make_track_read("vk", "vk_j_1", "D.A.N.C.E.", "Justice"), CandidateSource.ARTIST_SEARCH),
        # 3 tracks by Daft Punk should be capped at 2 across the whole wave
        CandidateTrack(_make_track_read("youtube", "dp_1", "Around the World", "Daft Punk"), CandidateSource.SIMILAR_TRACK),
        CandidateTrack(_make_track_read("youtube", "dp_2", "Harder Better", "Daft Punk"), CandidateSource.SIMILAR_TRACK),
        CandidateTrack(_make_track_read("youtube", "dp_3", "Robot Rock", "Daft Punk"), CandidateSource.SIMILAR_TRACK),
        # Other artist
        CandidateTrack(_make_track_read("youtube", "k_1", "Nightcall", "Kavinsky"), CandidateSource.PERSONAL_FEED),
    ]

    result = rank_and_mix(
        candidates,
        profile,
        seed="02.12.2026",
        limit=10,
        exclude_keys={("youtube", "excluded_1")},
        include_anchors=True,
    )

    ids = {(t.service, t.service_id) for t in result}
    assert ("youtube", "bad_1") not in ids
    assert ("youtube", "recent_1") not in ids
    # Only one copy of D.A.N.C.E.
    dance_count = sum(1 for t in result if t.title == "D.A.N.C.E.")
    assert dance_count == 1
    # Daft Punk capped at 2 across discovery + anchor
    dp_count = sum(1 for t in result if t.artist == "Daft Punk")
    assert dp_count <= 2
    # Anchor should be included in the mix
    assert ("youtube", "anchor_1") in ids


def test_feedback_endpoint_updates_counters(client: TestClient):
    headers = _auth_headers(client, "fb_user@example.com")

    for action in ("play_start", "play_complete", "skip", "dislike"):
        res = client.post(
            "/api/recommendations/feedback",
            json={
                "service": "youtube",
                "service_id": "vid_123",
                "action": action,
                "listened_ms": 45000,
                "duration_ms": 180000,
                "title": "Test Song",
                "artist": "Test Artist",
            },
            headers=headers,
        )
        assert res.status_code == 200, res.text

    data = res.json()
    assert data["play_count"] == 1
    assert data["complete_count"] == 1
    assert data["skip_count"] == 1
    assert data["disliked"] is True

    undis = client.post(
        "/api/recommendations/feedback",
        json={"service": "youtube", "service_id": "vid_123", "action": "undislike"},
        headers=headers,
    )
    assert undis.status_code == 200
    assert undis.json()["disliked"] is False


def test_wave_caching_dislike_invalidation_and_next(client: TestClient, monkeypatch):
    headers = _auth_headers(client, "cache_user@example.com")

    # Seed user with a liked track
    like_res = client.put(
        "/api/music/tracks/youtube/seed_vid/like",
        json={"title": "Seed Track", "artist": "Seed Artist", "duration": 200},
        headers=headers,
    )
    assert like_res.status_code in (200, 201), like_res.text

    mock_similar = AsyncMock(
        return_value=[
            _make_dto(Service.YOUTUBE, "rec_1", "Rec One", "Artist A"),
            _make_dto(Service.YOUTUBE, "rec_2", "Rec Two", "Artist B"),
            _make_dto(Service.YOUTUBE, "rec_3", "Rec Three", "Artist C"),
        ]
    )
    mock_search = AsyncMock(
        return_value=SearchResultDTO(
            query="Seed Artist",
            tracks=(_make_dto(Service.YOUTUBE, "rec_4", "Rec Four", "Artist D"),),
        )
    )
    monkeypatch.setattr(aggregator, "get_similar_tracks", mock_similar)
    monkeypatch.setattr(aggregator, "search", mock_search)

    # First call generates and caches
    w1 = client.get("/api/recommendations/wave", headers=headers)
    assert w1.status_code == 200, w1.text
    d1 = w1.json()
    assert d1["cached"] is False
    assert len(d1["tracks"]) >= 3

    # Second call hits daily cache
    w2 = client.get("/api/recommendations/wave", headers=headers)
    assert w2.status_code == 200
    assert w2.json()["cached"] is True

    # Dislike rec_1 -> invalidates cache and removes rec_1
    fb = client.post(
        "/api/recommendations/feedback",
        json={"service": "youtube", "service_id": "rec_1", "action": "dislike", "title": "Rec One", "artist": "Artist A"},
        headers=headers,
    )
    assert fb.status_code == 200

    w3 = client.get("/api/recommendations/wave", headers=headers)
    assert w3.status_code == 200
    d3 = w3.json()
    assert d3["cached"] is False
    assert all(t["service_id"] != "rec_1" for t in d3["tracks"])

    # Next batch excludes rec_2
    nxt = client.get(
        "/api/recommendations/next",
        params={"exclude": ["youtube:rec_2"], "seed_service": "youtube", "seed_service_id": "seed_vid"},
        headers=headers,
    )
    assert nxt.status_code == 200
    nxt_ids = {t["service_id"] for t in nxt.json()["tracks"]}
    assert "rec_1" not in nxt_ids
    assert "rec_2" not in nxt_ids

    # Similar tracks endpoint
    sim = client.get("/api/recommendations/similar/youtube/seed_vid", headers=headers)
    assert sim.status_code == 200
    assert len(sim.json()) == 3


def test_like_invalidates_wave_cache(client: TestClient, monkeypatch):
    headers = _auth_headers(client, "like_cache_user@example.com")

    # Seed initial like so the first wave is non-empty and gets cached
    init_like = client.put(
        "/api/music/tracks/youtube/seed_init/like",
        json={"title": "Init Seed", "artist": "Init Artist", "duration": 200},
        headers=headers,
    )
    assert init_like.status_code in (200, 201), init_like.text

    mock_similar = AsyncMock(
        return_value=[_make_dto(Service.YOUTUBE, "rec_a", "Rec A", "Artist A")]
    )
    mock_search = AsyncMock(return_value=SearchResultDTO(query="q", tracks=()))
    monkeypatch.setattr(aggregator, "get_similar_tracks", mock_similar)
    monkeypatch.setattr(aggregator, "search", mock_search)

    w1 = client.get("/api/recommendations/wave", headers=headers)
    assert w1.status_code == 200
    assert w1.json()["cached"] is False

    w2 = client.get("/api/recommendations/wave", headers=headers)
    assert w2.status_code == 200
    assert w2.json()["cached"] is True

    # Liking a track must invalidate the cached wave
    like_res = client.put(
        "/api/music/tracks/youtube/new_seed/like",
        json={"title": "New Seed", "artist": "New Artist", "duration": 180},
        headers=headers,
    )
    assert like_res.status_code in (200, 201), like_res.text

    w3 = client.get("/api/recommendations/wave", headers=headers)
    assert w3.status_code == 200
    assert w3.json()["cached"] is False


def test_spotify_adapter_recommendations(monkeypatch):
    from services.music.spotify import SpotifyAdapter

    adapter = SpotifyAdapter(token="test_tok")

    def fake_request(method: str, path: str, **kwargs):
        if path == "/tracks/sp_seed":
            return {"id": "sp_seed", "artists": [{"id": "art_1", "name": "Daft Punk"}]}
        if path == "/me/tracks":
            return {
                "items": [
                    {"track": {"id": "sp_seed", "name": "One More Time", "artists": [{"id": "art_1", "name": "Daft Punk"}]}}
                ]
            }
        if path == "/artists/art_1/top-tracks":
            return {
                "tracks": [
                    {
                        "id": "sp_seed",
                        "name": "One More Time",
                        "artists": [{"id": "art_1", "name": "Daft Punk"}],
                        "duration_ms": 320000,
                        "album": {"name": "Discovery", "images": []},
                    },
                    {
                        "id": "sp_rec_1",
                        "name": "Digital Love",
                        "artists": [{"id": "art_1", "name": "Daft Punk"}],
                        "duration_ms": 298000,
                        "album": {"name": "Discovery", "images": []},
                    },
                ]
            }
        return {}

    monkeypatch.setattr(adapter, "_request", fake_request)

    similar = adapter.get_similar_tracks("sp_seed", limit=10)
    assert len(similar) == 1
    assert similar[0].service_id == "sp_rec_1"
    assert similar[0].duration_ms == 298000

    personal = adapter.get_personal_recommendations(limit=10)
    assert len(personal) == 1
    assert personal[0].service_id == "sp_rec_1"


def test_rank_and_mix_penalizes_zero_duration_and_prefers_similar():
    profile = UserTasteProfile(
        user_id=1,
        artist_weights={"daft punk": 4.0},
    )
    zero_dur_home = TrackRead(
        id=1,
        track_key="youtube:home_1",
        service="youtube",
        service_id="home_1",
        title="Random Home Video",
        artist="Unknown",
        artists=["Unknown"],
        source="YT",
        sources=["YT"],
        duration=0,
        duration_ms=0,
        liked=False,
        external_url=None,
    )
    similar_track = _make_track_read("youtube", "sim_1", "Aerodynamic", "Daft Punk")

    res = rank_and_mix(
        [
            CandidateTrack(zero_dur_home, CandidateSource.PERSONAL_FEED),
            CandidateTrack(similar_track, CandidateSource.SIMILAR_TRACK),
        ],
        profile,
        seed="04.12.2026",
        limit=1,
        include_anchors=False,
    )
    assert len(res) == 1
    assert res[0].service_id == "sim_1"


def test_spotify_adapter_discovers_new_artists_and_caches(monkeypatch):
    from services.music import spotify as sp_mod
    from services.music.spotify import SpotifyAdapter

    # Clear module caches for test isolation
    sp_mod._ARTIST_TOP_TRACKS_CACHE.clear()
    sp_mod._ARTIST_GENRES_CACHE.clear()
    sp_mod._ARTIST_ALBUMS_TRACKS_CACHE.clear()
    sp_mod._GENRE_TRACKS_CACHE.clear()
    sp_mod._SEARCH_TRACKS_CACHE.clear()
    sp_mod._TRACK_ARTISTS_CACHE.clear()

    adapter = SpotifyAdapter(token="test_tok")
    calls: list[str] = []

    def fake_request(method: str, path: str, **kwargs):
        calls.append(path)
        params = kwargs.get("params") or {}
        if path == "/tracks/sp_seed_div":
            return {"id": "sp_seed_div", "name": "Genesis", "artists": [{"id": "art_j", "name": "Justice"}]}
        if path == "/artists/art_j":
            return {"id": "art_j", "name": "Justice", "genres": ["french electro"]}
        if path == "/search" and params.get("type") == "track" and "genre:" in str(params.get("q")):
            return {
                "tracks": {
                    "items": [
                        {
                            "id": "sp_same_art",
                            "name": "Phantom",
                            "artists": [{"id": "art_j", "name": "Justice"}],
                            "duration_ms": 200000,
                        },
                        {
                            "id": "sp_new_1",
                            "name": "Nightcall",
                            "artists": [{"id": "art_k", "name": "Kavinsky"}],
                            "duration_ms": 258000,
                        },
                    ]
                }
            }
        if path == "/artists/art_j/albums":
            return {
                "items": [
                    {"id": "alb_collab", "name": "Ed Rec Vol. X", "album_group": "appears_on", "images": []},
                ]
            }
        if path == "/albums/alb_collab/tracks":
            return {
                "items": [
                    {
                        "id": "sp_new_2",
                        "name": "Turbo Killer",
                        "artists": [{"id": "art_cb", "name": "Carpenter Brut"}],
                        "duration_ms": 208000,
                    }
                ]
            }
        if path == "/search" and params.get("type") == "track":
            return {
                "tracks": {
                    "items": [
                        {
                            "id": "sp_new_3",
                            "name": "Stress (Remix)",
                            "artists": [{"id": "art_rem", "name": "Mr. Oizo"}],
                            "duration_ms": 210000,
                        }
                    ]
                }
            }
        if path == "/me/tracks":
            return {
                "items": [
                    {"track": {"id": "sp_seed_div", "name": "Genesis", "artists": [{"id": "art_j", "name": "Justice"}]}}
                ]
            }
        return {}

    monkeypatch.setattr(adapter, "_request", fake_request)

    similar = adapter.get_similar_tracks("sp_seed_div", limit=10)
    sim_ids = {t.service_id for t in similar}
    # Discovered new artists via genre, appears_on album & deep search
    assert "sp_new_1" in sim_ids
    assert "sp_new_2" in sim_ids
    assert "sp_new_3" in sim_ids
    assert "sp_same_art" not in sim_ids

    # Repeated get_similar_tracks hits all TTL caches (0 Spotify HTTP requests)
    calls_before_sim2 = len(calls)
    similar2 = adapter.get_similar_tracks("sp_seed_div", limit=10)
    assert [t.service_id for t in similar2] == [t.service_id for t in similar]
    assert calls[calls_before_sim2:] == []

    # Personal recommendations reuse cached artist, genre, album & search lookups
    calls_before_pers = len(calls)
    personal = adapter.get_personal_recommendations(limit=10)
    assert any(t.service_id == "sp_new_1" for t in personal)
    assert "/artists/art_j" not in calls[calls_before_pers:]
    assert "/artists/art_j/albums" not in calls[calls_before_pers:]

    # Repeated personal recommendations only re-fetches /me/tracks
    calls_before_pers2 = len(calls)
    adapter.get_personal_recommendations(limit=10)
    assert calls[calls_before_pers2:] == ["/me/tracks"]


def test_spotify_adapter_pop_refreshed_credentials(monkeypatch):
    import httpx

    from services.music.spotify import SpotifyAdapter

    adapter = SpotifyAdapter(
        token="old_tok",
        refresh_token="ref_tok",
        client_id="cid",
        expires_at=0.0,
    )
    assert adapter.pop_refreshed_credentials() is None

    def fake_post(url: str, data: dict):
        req = httpx.Request("POST", url)
        return httpx.Response(
            200,
            json={"access_token": "fresh_tok", "refresh_token": "fresh_ref", "expires_in": 3600},
            request=req,
        )

    monkeypatch.setattr(adapter._client, "post", fake_post)
    adapter._refresh_access_token()

    creds = adapter.pop_refreshed_credentials()
    assert creds is not None
    assert creds[0] == "fresh_tok"
    assert creds[1] == "fresh_ref"
    assert creds[2] is not None and creds[2] > 0
    # Second pop returns None until another refresh happens
    assert adapter.pop_refreshed_credentials() is None


def test_rank_and_mix_excludes_liked_tracks_from_discovery():
    liked_sp = _make_track_read("spotify", "sp_liked_1", "One More Time", "Daft Punk", liked=True)
    liked_yt = _make_track_read("youtube", "yt_liked_1", "Instant Crush", "Daft Punk", liked=True)
    profile = UserTasteProfile(
        user_id=1,
        artist_weights={"daft punk": 10.0},
        known_keys={("spotify", "sp_liked_1"), ("youtube", "yt_liked_1")},
        liked_keys={("spotify", "sp_liked_1"), ("youtube", "yt_liked_1")},
        fallback_pool=[liked_sp, liked_yt],
    )

    candidates = [
        # Same-service liked track & cross-service copy of a liked track
        CandidateTrack(_make_track_read("spotify", "sp_liked_1", "One More Time", "Daft Punk"), CandidateSource.PERSONAL_FEED),
        CandidateTrack(_make_track_read("spotify", "sp_copy", "Instant Crush", "Daft Punk"), CandidateSource.ARTIST_SEARCH),
        # Unliked discovery tracks
        CandidateTrack(_make_track_read("spotify", "sp_new_1", "Nightcall", "Kavinsky"), CandidateSource.PERSONAL_FEED),
        CandidateTrack(_make_track_read("spotify", "sp_new_2", "Genesis", "Justice"), CandidateSource.SIMILAR_TRACK),
        CandidateTrack(_make_track_read("spotify", "sp_new_3", "Turbo Killer", "Carpenter Brut"), CandidateSource.SIMILAR_TRACK),
    ]

    res = rank_and_mix(
        candidates,
        profile,
        seed="04.12.2026",
        limit=4,
        include_anchors=False,
    )
    ids = {(t.service, t.service_id) for t in res}
    assert ("spotify", "sp_liked_1") not in ids
    assert ("spotify", "sp_copy") not in ids
    assert ids == {("spotify", "sp_new_1"), ("spotify", "sp_new_2"), ("spotify", "sp_new_3")}


def test_wave_excludes_disconnected_service_from_fallback_and_co_occurrence(client: TestClient, monkeypatch):
    import asyncio

    from sqlmodel import select

    from app.core.crypto import encrypt_secret
    from app.models.service_account import UserServiceAccount
    from app.models.user import User
    from tests.conftest import TestAsyncSessionLocal

    headers = _auth_headers(client, "only_sp_user@example.com")
    peer_headers = _auth_headers(client, "peer_yt_user@example.com")

    # Both users share a Spotify like, and both also have YouTube likes
    for h in (headers, peer_headers):
        r = client.put(
            "/api/music/tracks/spotify/shared_sp/like",
            json={"title": "Shared SP", "artist": "Daft Punk", "duration": 200},
            headers=h,
        )
        assert r.status_code in (200, 201), r.text

    assert client.put(
        "/api/music/tracks/youtube/old_yt_like/like",
        json={"title": "Old YT Track", "artist": "Justice", "duration": 200},
        headers=headers,
    ).status_code in (200, 201)

    assert client.put(
        "/api/music/tracks/youtube/peer_yt_only/like",
        json={"title": "Peer YT Track", "artist": "Moderat", "duration": 200},
        headers=peer_headers,
    ).status_code in (200, 201)

    # Link active Spotify account for only_sp_user
    async def _add_sp():
        async with TestAsyncSessionLocal() as db:
            user = (await db.exec(select(User).where(User.email == "only_sp_user@example.com"))).first()
            assert user is not None and user.id is not None
            db.add(
                UserServiceAccount(
                    user_id=user.id,
                    service=Service.SPOTIFY,
                    is_active=True,
                    token=encrypt_secret("sp_tok"),
                )
            )
            await db.commit()

    asyncio.run(_add_sp())

    monkeypatch.setattr(
        aggregator,
        "get_personal_recommendations",
        AsyncMock(return_value=[_make_dto(Service.SPOTIFY, "sp_rec_new", "Fresh SP", "Kavinsky")]),
    )
    monkeypatch.setattr(aggregator, "get_similar_tracks", AsyncMock(return_value=[]))
    monkeypatch.setattr(aggregator, "search", AsyncMock(return_value=SearchResultDTO(query="q", tracks=())))

    wave = client.get("/api/recommendations/wave", headers=headers)
    assert wave.status_code == 200, wave.text
    tracks = wave.json()["tracks"]
    assert len(tracks) >= 1
    assert all(t["service"] != "youtube" for t in tracks)
    assert any(t["service"] == "spotify" for t in tracks)
