import json
import time
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from services.music.base import AdapterError
from services.music.dto import ErrorKind, PlaybackKind, SearchType, Service
from services.music.spotify import _TRACK_CACHE, SpotifyAdapter


@pytest.fixture(autouse=True)
def _clear_spotify_track_cache():
    _TRACK_CACHE.clear()


def _mock_response(status_code: int, payload: dict | None = None) -> httpx.Response:
    req = httpx.Request("GET", "https://api.spotify.com/v1/test")
    if payload is None:
        return httpx.Response(status_code, request=req)
    return httpx.Response(status_code, json=payload, request=req)


def test_spotify_adapter_search_and_get():
    client = MagicMock(spec=httpx.Client)
    client.request.side_effect = [
        _mock_response(
            200,
            {
                "tracks": {
                    "items": [
                        {
                            "id": "tr1",
                            "name": "Bohemian Rhapsody",
                            "artists": [{"id": "ar1", "name": "Queen"}],
                            "album": {
                                "name": "A Night at the Opera",
                                "images": [{"url": "https://img.example/cover.jpg"}],
                            },
                            "duration_ms": 354000,
                            "is_playable": True,
                            "external_urls": {"spotify": "https://open.spotify.com/track/tr1"},
                            "external_ids": {"isrc": "GBUM71029604"},
                        }
                    ]
                },
                "albums": {
                    "items": [
                        {
                            "id": "al1",
                            "name": "A Night at the Opera",
                            "artists": [{"name": "Queen"}],
                            "release_date": "1975-11-21",
                            "total_tracks": 12,
                            "images": [{"url": "https://img.example/alb.jpg"}],
                        }
                    ]
                },
            },
        ),
        _mock_response(
            200,
            {
                "id": "tr1",
                "name": "Bohemian Rhapsody",
                "artists": [{"id": "ar1", "name": "Queen"}],
                "album": {"name": "A Night at the Opera", "images": []},
                "duration_ms": 354000,
            },
        ),
        _mock_response(404),
    ]

    adapter = SpotifyAdapter(token="tok123", client=client)
    res = adapter.search("Queen", types=frozenset({SearchType.TRACK, SearchType.ALBUM}), limit=5)

    assert len(res.tracks) == 1
    track = res.tracks[0]
    assert track.service == Service.SPOTIFY
    assert track.service_id == "tr1"
    assert track.title == "Bohemian Rhapsody"
    assert track.artists == ("Queen",)
    assert track.playback is not None
    assert track.playback.kind == PlaybackKind.SPOTIFY_SDK
    assert track.playback.ref == "spotify:track:tr1"
    assert track.isrc == "GBUM71029604"

    assert len(res.albums) == 1
    assert res.albums[0].year == 1975
    assert res.albums[0].tracks_count == 12

    fetched = adapter.get_track("tr1")
    assert fetched is not None
    assert fetched.title == "Bohemian Rhapsody"

    assert adapter.get_track("missing") is None


def test_spotify_adapter_refresh_on_expired_token():
    client = MagicMock(spec=httpx.Client)
    client.post.return_value = _mock_response(
        200,
        {"access_token": "new_tok", "expires_in": 3600},
    )
    client.request.side_effect = [
        _mock_response(
            200,
            {"items": [{"id": "pl1", "name": "My Mix", "owner": {"display_name": "Leo"}, "tracks": {"total": 10}}]},
        ),
        _mock_response(200, {"items": []}),
    ]

    extra = json.dumps({
        "refresh_token": "ref_tok",
        "client_id": "cid_123",
        "expires_at": time.time() - 10,
    })
    adapter = SpotifyAdapter.create_from_credentials(token="old_tok", extra_data=extra)
    assert isinstance(adapter, SpotifyAdapter)
    adapter._client = client

    playlists = adapter.get_user_playlists()
    assert len(playlists) == 1
    assert playlists[0].title == "My Mix"
    client.post.assert_called_once()
    assert adapter._token == "new_tok"


def test_spotify_adapter_rate_limit_error():
    client = MagicMock(spec=httpx.Client)
    client.request.return_value = _mock_response(429)
    adapter = SpotifyAdapter(token="tok", client=client)

    with pytest.raises(AdapterError) as exc:
        adapter.get_track("tr1")
    assert exc.value.kind == ErrorKind.RATE_LIMIT


def test_spotify_adapter_geo_block_error():
    client = MagicMock(spec=httpx.Client)
    client.request.return_value = _mock_response(
        403,
        {"error": {"status": 403, "message": "Spotify is unavailable in this country"}},
    )
    adapter = SpotifyAdapter(token="tok", client=client)

    with pytest.raises(AdapterError) as exc:
        adapter.get_track("tr1")
    assert exc.value.kind == ErrorKind.UNAVAILABLE
    assert "VPN" in str(exc.value)


def test_spotify_adapter_paginates_favorites():
    client = MagicMock(spec=httpx.Client)
    page1_items = [
        {"track": {"id": f"t{i}", "name": f"Track {i}", "artists": [{"name": "A"}]}}
        for i in range(50)
    ]
    page2_items = [
        {"track": {"id": f"t{i}", "name": f"Track {i}", "artists": [{"name": "A"}]}}
        for i in range(50, 75)
    ]
    client.request.side_effect = [
        _mock_response(200, {"items": page1_items, "next": "https://api.spotify.com/v1/me/tracks?offset=50&limit=50"}),
        _mock_response(200, {"items": page2_items, "next": None}),
    ]

    adapter = SpotifyAdapter(token="tok", client=client)
    favs = adapter.get_user_favorites(limit=100)
    assert len(favs) == 75
    assert favs[0].service_id == "t0"
    assert favs[-1].service_id == "t74"
    assert client.request.call_count == 2


def test_spotify_adapter_search_clamps_limit_to_10():
    client = MagicMock(spec=httpx.Client)
    client.request.return_value = _mock_response(200, {"tracks": {"items": []}})
    adapter = SpotifyAdapter(token="tok", client=client)

    adapter.search("Queen", limit=25)
    _, kwargs = client.request.call_args
    assert kwargs["params"]["limit"] == 10


def test_spotify_adapter_search_paginates_offset_and_chunks():
    client = MagicMock(spec=httpx.Client)
    page1_items = [
        {"id": f"t{i}", "name": f"Track {i}", "artists": [{"name": "A"}]}
        for i in range(10, 20)
    ]
    page2_items = [
        {"id": f"t{i}", "name": f"Track {i}", "artists": [{"name": "A"}]}
        for i in range(20, 30)
    ]
    client.request.side_effect = [
        _mock_response(200, {"tracks": {"items": page1_items, "next": "https://api.spotify.com/v1/search?offset=20"}}),
        _mock_response(200, {"tracks": {"items": page2_items, "next": "https://api.spotify.com/v1/search?offset=30"}}),
    ]
    adapter = SpotifyAdapter(token="tok", client=client)

    res = adapter.search("Queen", limit=15, offset=10)
    assert len(res.tracks) == 15
    assert res.tracks[0].service_id == "t10"
    assert res.tracks[-1].service_id == "t24"
    assert res.has_more is True
    assert client.request.call_count == 2
    assert client.request.call_args_list[0].kwargs["params"]["offset"] == 10
    assert client.request.call_args_list[1].kwargs["params"]["offset"] == 20


def test_spotify_adapter_paginates_album_tracks():
    client = MagicMock(spec=httpx.Client)
    page1_items = [
        {"id": f"t{i}", "name": f"Track {i}", "artists": [{"name": "Artist"}]}
        for i in range(50)
    ]
    page2_items = [
        {"id": f"t{i}", "name": f"Track {i}", "artists": [{"name": "Artist"}]}
        for i in range(50, 65)
    ]
    client.request.side_effect = [
        _mock_response(
            200,
            {
                "id": "alb1",
                "name": "Big Album",
                "artists": [{"name": "Artist"}],
                "images": [{"url": "https://img/alb.jpg"}],
                "total_tracks": 65,
                "tracks": {
                    "items": page1_items,
                    "next": "https://api.spotify.com/v1/albums/alb1/tracks?offset=50&limit=50",
                },
            },
        ),
        _mock_response(200, {"items": page2_items, "next": None}),
    ]

    adapter = SpotifyAdapter(token="tok", client=client)
    alb = adapter.get_album("alb1")
    assert alb is not None
    assert alb.tracks is not None
    assert len(alb.tracks) == 65
    assert alb.tracks[0].service_id == "t0"
    assert alb.tracks[-1].service_id == "t64"
    assert alb.tracks[-1].album == "Big Album"
    assert client.request.call_count == 2


def test_spotify_adapter_uses_playlist_snapshot_cache():
    client = MagicMock(spec=httpx.Client)
    pl_payload = {
        "id": "pl_snap",
        "name": "Cached Mix",
        "snapshot_id": "snap_v1",
        "owner": {"display_name": "Leo"},
        "tracks": {
            "total": 2,
            "items": [
                {"track": {"id": "t1", "name": "One", "artists": [{"name": "A"}]}},
            ],
            "next": "https://api.spotify.com/v1/playlists/pl_snap/tracks?offset=1",
        },
    }
    page2_payload = {
        "items": [{"track": {"id": "t2", "name": "Two", "artists": [{"name": "A"}]}}],
        "next": None,
    }
    client.request.side_effect = [
        _mock_response(200, pl_payload),
        _mock_response(200, page2_payload),
        _mock_response(200, pl_payload),
    ]

    adapter = SpotifyAdapter(token="tok", client=client)
    first = adapter.get_playlist("pl_snap")
    second = adapter.get_playlist("pl_snap")
    assert first is not None and first.tracks is not None and len(first.tracks) == 2
    assert second is not None and second.tracks is not None and len(second.tracks) == 2
    # Second call matched snapshot_id and skipped /tracks pagination
    assert client.request.call_count == 3


def test_spotify_adapter_formats_retry_after_on_429():
    client = MagicMock(spec=httpx.Client)
    client.request.return_value = httpx.Response(
        429,
        headers={"Retry-After": "3600"},
        json={"error": {"status": 429, "message": "Too many requests"}},
    )
    adapter = SpotifyAdapter(token="tok", client=client)

    with pytest.raises(AdapterError) as exc:
        adapter.get_track("tr1")
    assert exc.value.kind == ErrorKind.RATE_LIMIT
    assert "через 1 ч" in str(exc.value)


def test_spotify_adapter_sync_user_favorites_incremental():
    client = MagicMock(spec=httpx.Client)
    # 1. Fast-path: same added_at & total -> 1 request, 0 items returned
    client.request.return_value = _mock_response(
        200,
        {
            "total": 10,
            "items": [
                {"added_at": "2026-12-01T10:00:00Z", "track": {"id": "t1", "name": "Old", "artists": [{"name": "A"}]}},
            ],
            "next": "https://api.spotify.com/v1/me/tracks?offset=50",
        },
    )
    adapter = SpotifyAdapter(token="tok", client=client)
    items, latest_id, latest, total, is_full = adapter.sync_user_favorites(
        known_latest_added_at="2026-12-01T10:00:00Z",
        known_total=10,
        known_latest_track_id="t1",
    )
    assert items == []
    assert latest_id == "t1"
    assert latest == "2026-12-01T10:00:00Z"
    assert total == 10
    assert is_full is False
    assert client.request.call_count == 1

    # 2. Incremental: 1 new track added above known_latest_added_at -> 1 request, only new track returned
    client.request.reset_mock()
    client.request.return_value = _mock_response(
        200,
        {
            "total": 11,
            "items": [
                {"added_at": "2026-12-02T12:00:00Z", "track": {"id": "t_new", "name": "New", "artists": [{"name": "A"}]}},
                {"added_at": "2026-12-01T10:00:00Z", "track": {"id": "t1", "name": "Old", "artists": [{"name": "A"}]}},
            ],
            "next": "https://api.spotify.com/v1/me/tracks?offset=50",
        },
    )
    items, latest_id, latest, total, is_full = adapter.sync_user_favorites(
        known_latest_added_at="2026-12-01T10:00:00Z",
        known_total=10,
        known_latest_track_id="t1",
    )
    assert [t.service_id for t, _ in items] == ["t_new"]
    assert latest_id == "t_new"
    assert latest == "2026-12-02T12:00:00Z"
    assert total == 11
    assert is_full is False
    assert client.request.call_count == 1


def test_spotify_oauth_exchange_and_token_endpoint(client: TestClient):
    from tests.test_music_api import get_auth_headers

    headers = get_auth_headers(client, "spotifyuser@example.com")

    cfg_resp = client.get("/api/services/spotify/oauth/config")
    assert cfg_resp.status_code == 200
    assert "has_server_client" in cfg_resp.json()

    # Non-premium account should be rejected
    mock_async_client = AsyncMock()
    mock_async_client.__aenter__.return_value = mock_async_client
    mock_async_client.post.return_value = _mock_response(
        200,
        {"access_token": "sp_acc", "refresh_token": "sp_ref", "expires_in": 3600},
    )
    mock_async_client.get.return_value = _mock_response(
        200,
        {"id": "u1", "display_name": "Free User", "product": "free"},
    )

    with patch("app.api.services.httpx.AsyncClient", return_value=mock_async_client):
        resp = client.post(
            "/api/services/spotify/oauth/exchange",
            json={
                "code": "auth_code",
                "code_verifier": "verifier",
                "redirect_uri": "http://127.0.0.1:5173/spotify-callback",
                "client_id": "user_cid",
            },
            headers=headers,
        )
    assert resp.status_code == 400
    assert "Premium" in resp.json()["detail"]

    # Premium account succeeds
    mock_async_client.get.return_value = _mock_response(
        200,
        {"id": "u2", "display_name": "Premium Leo", "product": "premium"},
    )
    with patch("app.api.services.httpx.AsyncClient", return_value=mock_async_client):
        resp = client.post(
            "/api/services/spotify/oauth/exchange",
            json={
                "code": "auth_code",
                "code_verifier": "verifier",
                "redirect_uri": "http://127.0.0.1:5173/spotify-callback",
                "client_id": "user_cid",
            },
            headers=headers,
        )
    assert resp.status_code == 200
    assert resp.json()["status"] == "connected"
    assert resp.json()["account_name"] == "Premium Leo"

    tok_resp = client.get("/api/services/spotify/token", headers=headers)
    assert tok_resp.status_code == 200
    assert tok_resp.json()["access_token"] == "sp_acc"

    # Omitted `product` field (Spotify Dev/Personal tier /v1/me) also succeeds
    mock_async_client.get.return_value = _mock_response(
        200,
        {"id": "u3", "display_name": "DevMode User"},
    )
    with patch("app.api.services.httpx.AsyncClient", return_value=mock_async_client):
        resp_no_product = client.post(
            "/api/services/spotify/oauth/exchange",
            json={
                "code": "auth_code",
                "code_verifier": "verifier",
                "redirect_uri": "http://127.0.0.1:5173/spotify-callback",
                "client_id": "user_cid",
            },
            headers=headers,
        )
    assert resp_no_product.status_code == 200
    assert resp_no_product.json()["account_name"] == "DevMode User"


def test_spotify_adapter_get_track_uses_ttl_cache():
    from services.music import spotify as sp_mod

    sp_mod._TRACK_CACHE.clear()
    client = MagicMock(spec=httpx.Client)
    client.request.return_value = _mock_response(
        200,
        {
            "id": "cached_tr1",
            "name": "Cached Track",
            "artists": [{"id": "a1", "name": "Artist"}],
            "duration_ms": 200000,
        },
    )
    adapter = SpotifyAdapter(token="tok", client=client)

    t1 = adapter.get_track("cached_tr1")
    t2 = adapter.get_track("cached_tr1")
    assert t1 is not None and t2 is not None
    assert t1.service_id == "cached_tr1"
    assert client.request.call_count == 1


def test_get_track_endpoint_maps_adapter_rate_limit_to_429(client: TestClient, monkeypatch):
    from services.music.aggregator import aggregator

    monkeypatch.setattr(
        aggregator,
        "get_track",
        AsyncMock(side_effect=AdapterError(ErrorKind.RATE_LIMIT, "Превышен лимит запросов к Spotify", 429)),
    )
    resp = client.get("/api/music/tracks/spotify/some_id")
    assert resp.status_code == 429
    assert "лимит" in resp.json()["detail"].lower()


def test_spotify_adapter_rejects_malicious_service_ids():
    client = MagicMock(spec=httpx.Client)
    adapter = SpotifyAdapter(token="tok123", client=client)

    for bad_id in ("../me", "tr1?market=US", "a/b", "id#frag", ""):
        assert adapter.get_track(bad_id) is None
        assert adapter.get_artist(bad_id) is None
        assert adapter.get_artist_profile(bad_id) is None
        assert adapter.get_album(bad_id) is None
        assert adapter.get_playlist(bad_id) is None

    client.request.assert_not_called()


def test_spotify_adapter_forces_refresh_on_401_with_future_expires_at():
    client = MagicMock(spec=httpx.Client)
    client.request.side_effect = [
        _mock_response(401),
        _mock_response(
            200,
            {
                "id": "tr_refreshed",
                "name": "Refreshed Song",
                "artists": [{"id": "a1", "name": "Artist"}],
                "duration_ms": 180000,
            },
        ),
    ]
    client.post.return_value = _mock_response(
        200,
        {"access_token": "new_tok", "expires_in": 3600},
    )
    adapter = SpotifyAdapter(
        token="revoked_tok",
        refresh_token="ref_tok",
        client_id="cid",
        expires_at=time.time() + 3600,
        client=client,
    )

    track = adapter.get_track("tr_refreshed")
    assert track is not None
    assert track.service_id == "tr_refreshed"
    client.post.assert_called_once()
    refreshed = adapter.pop_refreshed_credentials()
    assert refreshed is not None and refreshed[0] == "new_tok"
