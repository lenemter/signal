from types import SimpleNamespace
from typing import Any

import services.music.youtube_data_api as yt_api_mod
from services.music.youtube_data_api import YouTubeDataApi, YouTubeDataApiError


def test_is_short_video_uses_head_redirect(monkeypatch) -> None:
    yt_api_mod._shorts_cache.clear()
    api = YouTubeDataApi({"refresh_token": "rt"}, client_id="cid", client_secret="sec")
    calls: list[str] = []

    def fake_head(url: str, **kwargs: Any) -> Any:
        calls.append(url)
        if url.endswith("/short_long"):
            return SimpleNamespace(status_code=200, headers={})
        return SimpleNamespace(status_code=303, headers={"location": "https://www.youtube.com/watch?v=normal_short_dur"})

    monkeypatch.setattr(api._http, "head", fake_head)

    assert api._is_short_video("short_long") is True
    assert api._is_short_video("normal_short_dur") is False
    # Cached on second call
    assert api._is_short_video("short_long") is True
    assert len(calls) == 2


def test_liked_tracks_uses_lm_and_filters_shorts_by_head(monkeypatch) -> None:
    yt_api_mod._shorts_cache.clear()
    api = YouTubeDataApi({"refresh_token": "rt"}, client_id="cid", client_secret="sec")
    monkeypatch.setattr(api, "_is_short_video", lambda vid, client=None: vid == "vid_long_short")

    calls: list[dict[str, Any]] = []

    def fake_get(path: str, params: dict[str, Any]) -> dict[str, Any]:
        calls.append({"path": path, "params": params})
        if path == "playlistItems":
            assert params["playlistId"] == "LM"
            return {
                "items": [
                    {"contentDetails": {"videoId": "vid_tagged_short"}},
                    {"contentDetails": {"videoId": "vid_long_short"}},
                    {"contentDetails": {"videoId": "vid_ost_gaming"}},
                    {"contentDetails": {"videoId": "vid_short_song"}},
                ]
            }
        assert path == "videos"
        return {
            "items": [
                {
                    "id": "vid_tagged_short",
                    "snippet": {"title": "Cool beat #shorts", "channelTitle": "Creator", "categoryId": "10"},
                    "contentDetails": {"duration": "PT35S"},
                    "status": {"embeddable": True, "privacyStatus": "public"},
                },
                {
                    "id": "vid_long_short",
                    "snippet": {"title": "2m Short without tag", "channelTitle": "Creator", "categoryId": "10"},
                    "contentDetails": {"duration": "PT2M20S"},
                    "status": {"embeddable": True, "privacyStatus": "public"},
                },
                {
                    "id": "vid_ost_gaming",
                    "snippet": {"title": "Game OST", "channelTitle": "Composer", "categoryId": "20"},
                    "contentDetails": {"duration": "PT2M40S"},
                    "status": {"embeddable": True, "privacyStatus": "public"},
                },
                {
                    "id": "vid_short_song",
                    "snippet": {"title": "Short Song", "channelTitle": "Artist", "categoryId": "10"},
                    "contentDetails": {"duration": "PT30S"},
                    "status": {"embeddable": True, "privacyStatus": "public"},
                },
            ]
        }

    monkeypatch.setattr(api, "_get", fake_get)

    tracks = api.liked_tracks(limit=10)

    assert [t.service_id for t in tracks] == ["vid_ost_gaming", "vid_short_song"]
    assert [c["path"] for c in calls] == ["playlistItems", "videos"]


def test_liked_tracks_returns_empty_when_lm_missing(monkeypatch) -> None:
    api = YouTubeDataApi({"refresh_token": "rt"}, client_id="cid", client_secret="sec")

    def fake_get(path: str, params: dict[str, Any]) -> dict[str, Any]:
        raise YouTubeDataApiError("YouTube Data API: HTTP 404 playlistNotFound")

    monkeypatch.setattr(api, "_get", fake_get)

    assert api.liked_tracks(limit=10) == []
    assert api.sync_liked_tracks() == ([], None, None, 0, True)


def test_sync_liked_tracks_lm_fast_path_and_incremental(monkeypatch) -> None:
    yt_api_mod._shorts_cache.clear()
    api = YouTubeDataApi({"refresh_token": "rt"}, client_id="cid", client_secret="sec")
    monkeypatch.setattr(api, "_is_short_video", lambda vid, client=None: vid == "vid_new_short")

    # 1. Fast-path: nothing changed -> single playlistItems call
    calls_fast: list[str] = []

    def fake_get_fast(path: str, params: dict[str, Any]) -> dict[str, Any]:
        calls_fast.append(path)
        return {
            "pageInfo": {"totalResults": 64},
            "items": [{"contentDetails": {"videoId": "vid_old"}}],
        }

    monkeypatch.setattr(api, "_get", fake_get_fast)
    items, latest_id, latest_added, total, is_full = api.sync_liked_tracks(
        known_latest_track_id="vid_old",
        known_total=64,
    )
    assert items == []
    assert latest_id == "vid_old"
    assert latest_added is None
    assert total == 64
    assert is_full is False
    assert calls_fast == ["playlistItems"]

    # 2. Incremental: 2 new items (1 short, 1 music) before known video id
    def fake_get_inc(path: str, params: dict[str, Any]) -> dict[str, Any]:
        if path == "playlistItems":
            return {
                "pageInfo": {"totalResults": 66},
                "items": [
                    {"contentDetails": {"videoId": "vid_new_short"}},
                    {"contentDetails": {"videoId": "vid_new_song"}},
                    {"contentDetails": {"videoId": "vid_old"}},
                ],
            }
        assert path == "videos"
        assert params["id"] == "vid_new_short,vid_new_song"
        return {
            "items": [
                {
                    "id": "vid_new_short",
                    "snippet": {"title": "Short", "channelTitle": "Creator", "categoryId": "10"},
                    "contentDetails": {"duration": "PT1M30S"},
                    "status": {"embeddable": True, "privacyStatus": "public"},
                },
                {
                    "id": "vid_new_song",
                    "snippet": {"title": "New Song", "channelTitle": "Band", "categoryId": "20"},
                    "contentDetails": {"duration": "PT3M10S"},
                    "status": {"embeddable": True, "privacyStatus": "public"},
                },
            ]
        }

    monkeypatch.setattr(api, "_get", fake_get_inc)
    items, latest_id, latest_added, total, is_full = api.sync_liked_tracks(
        known_latest_track_id="vid_old",
        known_total=64,
    )
    assert [t.service_id for t, _ in items] == ["vid_new_song"]
    assert latest_id == "vid_new_short"
    assert latest_added is None
    assert total == 66
    assert is_full is False


def test_sync_liked_tracks_captures_published_at_separately(monkeypatch) -> None:
    yt_api_mod._shorts_cache.clear()
    api = YouTubeDataApi({"refresh_token": "rt"}, client_id="cid", client_secret="sec")
    monkeypatch.setattr(api, "_is_short_video", lambda vid, client=None: False)

    seen_parts: list[str] = []

    def fake_get(path: str, params: dict[str, Any]) -> dict[str, Any]:
        if path == "playlistItems":
            seen_parts.append(str(params["part"]))
            return {
                "pageInfo": {"totalResults": 2},
                "items": [
                    {
                        "snippet": {"publishedAt": "2026-06-10T12:00:00Z"},
                        "contentDetails": {"videoId": "vid_newer"},
                    },
                    {
                        "snippet": {"publishedAt": "2026-05-01T08:30:00Z"},
                        "contentDetails": {"videoId": "vid_older"},
                    },
                ],
            }
        assert path == "videos"
        return {
            "items": [
                {
                    "id": "vid_newer",
                    "snippet": {"title": "Newer", "channelTitle": "Band", "categoryId": "10"},
                    "contentDetails": {"duration": "PT3M00S"},
                    "status": {"embeddable": True, "privacyStatus": "public"},
                },
                {
                    "id": "vid_older",
                    "snippet": {"title": "Older", "channelTitle": "Band", "categoryId": "10"},
                    "contentDetails": {"duration": "PT3M10S"},
                    "status": {"embeddable": True, "privacyStatus": "public"},
                },
            ]
        }

    monkeypatch.setattr(api, "_get", fake_get)

    # Full sync populates separate latest_track_id and latest_added_at
    items, latest_id, latest_added, total, is_full = api.sync_liked_tracks()
    assert seen_parts == ["snippet,contentDetails"]
    assert is_full is True
    assert total == 2
    assert latest_id == "vid_newer"
    assert latest_added == "2026-06-10T12:00:00Z"
    assert [(t.service_id, ts) for t, ts in items] == [
        ("vid_newer", "2026-06-10T12:00:00Z"),
        ("vid_older", "2026-05-01T08:30:00Z"),
    ]

    # Subsequent call with matching track_id, added_at, and total hits fast-path
    items2, latest_id2, latest_added2, total2, is_full2 = api.sync_liked_tracks(
        known_latest_track_id=latest_id,
        known_latest_added_at=latest_added,
        known_total=2,
    )
    assert items2 == []
    assert latest_id2 == "vid_newer"
    assert latest_added2 == "2026-06-10T12:00:00Z"
    assert total2 == 2
    assert is_full2 is False


def test_playlist_filters_non_music_and_shorts(monkeypatch) -> None:
    yt_api_mod._shorts_cache.clear()
    api = YouTubeDataApi({"refresh_token": "rt"}, client_id="cid", client_secret="sec")
    monkeypatch.setattr(api, "_is_short_video", lambda vid, client=None: vid == "vid_short")

    def fake_get(path: str, params: dict[str, Any]) -> dict[str, Any]:
        if path == "playlists":
            return {
                "items": [
                    {
                        "id": "PL123",
                        "snippet": {"title": "Mixed", "channelTitle": "User"},
                        "contentDetails": {"itemCount": 3},
                    }
                ]
            }
        if path == "playlistItems":
            return {
                "items": [
                    {"contentDetails": {"videoId": "vid_short"}},
                    {"contentDetails": {"videoId": "vid_vlog"}},
                    {"contentDetails": {"videoId": "vid_song"}},
                ]
            }
        assert path == "videos"
        return {
            "items": [
                {
                    "id": "vid_short",
                    "snippet": {"title": "Long Short", "channelTitle": "User", "categoryId": "10"},
                    "contentDetails": {"duration": "PT1M40S"},
                    "status": {"embeddable": True, "privacyStatus": "public"},
                },
                {
                    "id": "vid_vlog",
                    "snippet": {"title": "Cooking", "channelTitle": "Chef", "categoryId": "22"},
                    "contentDetails": {"duration": "PT40S"},
                    "status": {"embeddable": True, "privacyStatus": "public"},
                },
                {
                    "id": "vid_song",
                    "snippet": {"title": "Real Track", "channelTitle": "Band", "categoryId": "10"},
                    "contentDetails": {"duration": "PT3M20S"},
                    "status": {"embeddable": True, "privacyStatus": "public"},
                },
            ]
        }

    monkeypatch.setattr(api, "_get", fake_get)

    dto = api.playlist("PL123")
    assert dto is not None
    assert dto.tracks is not None
    assert [t.service_id for t in dto.tracks] == ["vid_song"]
