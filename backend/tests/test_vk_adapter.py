import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from curl_cffi.requests.exceptions import RequestException, Timeout

from app.config import settings
from services.music.base import AdapterError
from services.music.dto import ErrorKind, SearchType, Service
from services.music.vk import (
    VkMusicAdapter,
    _audio_ref,
    _none_if_empty,
    _to_playlist,
    _to_track,
    _translate_errors,
)


def make_song(**kw):
    data = {
        "track_id": 111, "owner_id": 222, "title": "Song", "artist": "Artist",
        "url": "https://cdn.test/a.mp3", "duration": 180,
    }
    data.update(kw)
    return SimpleNamespace(**data)


def make_playlist(**kw):
    data = {
        "owner_id": 1, "playlist_id": 2, "title": "My PL", "description": "desc",
        "count": 1, "photo": "https://cdn.test/p.jpg", "access_key": None,
    }
    data.update(kw)
    return SimpleNamespace(**data)


@pytest.fixture
def vk():
    """Подменяет vkpymusic.Service и отдаёт мок клиента VK."""
    with patch("services.music.vk.VkService") as service_cls:
        yield service_cls.return_value


@pytest.fixture
def adapter(vk):
    return VkMusicAdapter("token", "user-agent", min_interval=0)


# ---------- вспомогательные функции ----------

def test_none_if_empty():
    assert _none_if_empty(None) is None
    assert _none_if_empty("   ") is None
    assert _none_if_empty(" x ") == "x"
    assert _none_if_empty(0) == "0"


def test_audio_ref():
    assert _audio_ref(1, 2) == "1_2"
    assert _audio_ref(-1, 2, "key") == "-1_2_key"


def test_translate_errors_maps_exceptions():
    with pytest.raises(AdapterError) as exc, _translate_errors():
        raise Timeout("slow")
    assert exc.value.kind == ErrorKind.TIMEOUT

    with pytest.raises(AdapterError) as exc, _translate_errors():
        raise RequestException("net")
    assert exc.value.kind == ErrorKind.UNAVAILABLE

    with pytest.raises(AdapterError) as exc, _translate_errors():
        raise OSError("disk")
    assert exc.value.kind == ErrorKind.UNAVAILABLE

    with pytest.raises(AdapterError) as exc, _translate_errors():
        raise KeyError("x")
    assert exc.value.kind == ErrorKind.UNKNOWN


def test_translate_errors_passes_adapter_error_through():
    original = AdapterError(ErrorKind.AUTH_FAILED, "no", 401)
    with pytest.raises(AdapterError) as exc, _translate_errors():
        raise original
    assert exc.value is original


# ---------- конвертеры ----------

def test_to_track_basic():
    dto = _to_track(make_song())
    assert dto is not None
    assert dto.service == Service.VK
    assert dto.service_id == "222_111"
    assert dto.title == "Song"
    assert dto.artists == ("Artist",)
    assert dto.duration_ms == 180_000
    assert dto.is_playable is True
    assert dto.direct_audio_url is None  # без with_url ссылку не отдаём
    assert dto.external_url == "https://vk.com/audio222_111"


def test_to_track_with_url():
    dto = _to_track(make_song(), with_url=True)
    assert dto is not None
    assert dto.direct_audio_url == "https://cdn.test/a.mp3"


def test_to_track_without_url_is_not_playable():
    dto = _to_track(make_song(url=""), with_url=True)
    assert dto is not None
    assert dto.is_playable is False
    assert dto.direct_audio_url is None


def test_to_track_invalid_returns_none():
    assert _to_track(None) is None
    assert _to_track(make_song(title="  ")) is None
    assert _to_track(make_song(track_id=0)) is None
    assert _to_track(make_song(owner_id=0)) is None


def test_to_track_no_artist_and_duration():
    dto = _to_track(make_song(artist=None, duration=None))
    assert dto is not None
    assert dto.artists == ()
    assert dto.duration_ms is None


def test_to_playlist():
    dto = _to_playlist(make_playlist())
    assert dto is not None
    assert dto.service_id == "1_2"
    assert dto.title == "My PL"
    assert dto.tracks_count == 1
    assert dto.artwork_url == "https://cdn.test/p.jpg"
    assert dto.external_url == "https://vk.com/music/playlist/1_2"


def test_to_playlist_with_access_key():
    dto = _to_playlist(make_playlist(access_key="abc"))
    assert dto is not None
    assert dto.service_id == "1_2_abc"


def test_to_playlist_invalid_returns_none():
    assert _to_playlist(None) is None
    assert _to_playlist(make_playlist(title="")) is None
    assert _to_playlist(make_playlist(playlist_id=None)) is None


# ---------- конструктор и учётные данные ----------

def test_init_requires_token_and_user_agent():
    with pytest.raises(AdapterError) as exc:
        VkMusicAdapter("", "ua")
    assert exc.value.kind == ErrorKind.AUTH_FAILED
    with pytest.raises(AdapterError):
        VkMusicAdapter("token", "")


def test_init_validate_token_rejected(vk):
    vk.is_token_valid.return_value = False
    with pytest.raises(AdapterError) as exc:
        VkMusicAdapter("token", "ua", validate_token=True, min_interval=0)
    assert exc.value.kind == ErrorKind.AUTH_FAILED


def test_create_from_credentials_without_token_is_none():
    assert VkMusicAdapter.create_from_credentials(token=None) is None


def test_create_from_credentials_uses_user_agent_from_extra_data():
    with patch("services.music.vk.VkService") as service_cls:
        result = VkMusicAdapter.create_from_credentials(
            token="tok", extra_data=json.dumps({"user_agent": "UA"})
        )
    assert isinstance(result, VkMusicAdapter)
    service_cls.assert_called_once_with("UA", "tok")


def test_create_from_credentials_default_user_agent():
    with patch("services.music.vk.VkService") as service_cls:
        result = VkMusicAdapter.create_from_credentials(token="tok", extra_data="not json")
    assert isinstance(result, VkMusicAdapter)
    service_cls.assert_called_once_with(settings.VK_DEFAULT_USER_AGENT, "tok")


# ---------- поиск ----------

def test_search_tracks(adapter, vk):
    vk.search_songs_by_text.return_value = [make_song(), make_song(track_id=112)]
    result = adapter.search("query", limit=5)
    assert [t.service_id for t in result.tracks] == ["222_111", "222_112"]
    vk.search_songs_by_text.assert_called_once_with("query", count=5, offset=0)


def test_search_respects_limit(adapter, vk):
    vk.search_songs_by_text.return_value = [make_song(track_id=i) for i in range(1, 6)]
    assert len(adapter.search("q", limit=2).tracks) == 2


def test_search_empty_query_makes_no_requests(adapter, vk):
    result = adapter.search("   ")
    assert result.tracks == ()
    vk.search_songs_by_text.assert_not_called()


def test_search_playlists(adapter, vk):
    vk.search_playlists_by_text.return_value = [make_playlist()]
    result = adapter.search("q", types=frozenset({SearchType.PLAYLIST}))
    assert len(result.playlists) == 1
    vk.search_songs_by_text.assert_not_called()


def test_search_artists_not_supported(adapter, vk):
    result = adapter.search("q", types=frozenset({SearchType.ARTIST}))
    assert result.tracks == ()
    assert len(result.errors) == 1
    assert result.errors[0].kind == ErrorKind.NOT_SUPPORTED
    assert result.errors[0].service == Service.VK
    vk.search_songs_by_text.assert_not_called()


# ---------- получение объектов ----------

def test_get_track_returns_url(adapter, vk):
    vk.get_songs_by_id.return_value = [make_song()]
    dto = adapter.get_track("222_111")
    assert dto is not None
    assert dto.direct_audio_url == "https://cdn.test/a.mp3"
    vk.get_songs_by_id.assert_called_once_with(["222_111"])


def test_get_track_not_found(adapter, vk):
    vk.get_songs_by_id.return_value = []
    assert adapter.get_track("222_111") is None


def test_get_track_unavailable_returns_none(adapter, vk):
    vk.get_songs_by_id.side_effect = RequestException("down")
    assert adapter.get_track("222_111") is None


def test_get_track_invalid_id_raises(adapter):
    with pytest.raises(AdapterError) as exc:
        adapter.get_track("not-an-id")
    assert exc.value.kind == ErrorKind.UNKNOWN


def test_get_artist_not_supported(adapter):
    with pytest.raises(AdapterError) as exc:
        adapter.get_artist("1")
    assert exc.value.kind == ErrorKind.NOT_SUPPORTED


def test_get_playlist_invalid_id_raises(adapter):
    with pytest.raises(AdapterError):
        adapter.get_playlist("garbage")


def test_get_playlist_with_tracks(adapter, vk):
    vk.get_playlists_by_userid.return_value = [make_playlist(count=1)]
    vk.get_songs_by_playlist_id.return_value = [make_song()]
    dto = adapter.get_playlist("1_2")
    assert dto is not None
    assert dto.title == "My PL"
    assert [t.service_id for t in dto.tracks] == ["222_111"]


# ---------- личная библиотека ----------

def test_get_user_favorites(adapter, vk):
    vk.get_songs_by_userid.return_value = [make_song()]
    tracks = adapter.get_user_favorites(account_id="222")
    assert len(tracks) == 1
    assert tracks[0].direct_audio_url == "https://cdn.test/a.mp3"
    vk.get_songs_by_userid.assert_called_once_with(222, count=50)


def test_get_user_favorites_without_account_id(adapter, vk):
    assert adapter.get_user_favorites(account_id=None) == []
    assert adapter.get_user_favorites(account_id="abc") == []
    vk.get_songs_by_userid.assert_not_called()


def test_get_user_favorites_raises_adapter_error(adapter, vk):
    from vkpymusic.vk_api import VkApiException

    vk.get_songs_by_userid.side_effect = VkApiException(5, "invalid token", {})
    with pytest.raises(AdapterError) as exc:
        adapter.get_user_favorites(account_id="222")
    assert exc.value.kind is ErrorKind.AUTH_FAILED


def test_get_user_playlists(adapter, vk):
    vk.get_playlists_by_userid.return_value = [make_playlist()]
    result = adapter.get_user_playlists(account_id="222")
    assert len(result) == 1
    vk.get_playlists_by_userid.assert_called_once_with(222, count=50)
    assert adapter.get_user_playlists(account_id=None) == []


def test_get_user_playlists_raises_adapter_error(adapter, vk):
    from requests import RequestException

    vk.get_playlists_by_userid.side_effect = RequestException("network error")
    with pytest.raises(AdapterError) as exc:
        adapter.get_user_playlists(account_id="222")
    assert exc.value.kind is ErrorKind.UNAVAILABLE


def test_search_albums(adapter, vk):
    vk.search_albums_by_text.return_value = [make_playlist(title="VK Album")]
    result = adapter.search("album", types=frozenset({SearchType.ALBUM}), limit=5)
    assert len(result.albums) == 1
    assert result.albums[0].title == "VK Album"
    vk.search_albums_by_text.assert_called_once_with("album", count=5, offset=0)


def test_get_album(adapter, vk):
    vk.get_playlists_by_userid.return_value = [make_playlist(title="VK Album", count=1)]
    vk.get_songs_by_playlist_id.return_value = [make_song()]
    alb = adapter.get_album("1_2")
    assert alb is not None
    assert alb.title == "VK Album"
    assert alb.tracks is not None
    assert len(alb.tracks) == 1


def test_sync_user_favorites_without_account_id(adapter):
    assert adapter.sync_user_favorites(account_id=None) is None
    assert adapter.sync_user_favorites(account_id="abc") is None


def test_sync_user_favorites_extracts_date_and_supports_incremental(adapter):
    raw_items = [
        {
            "id": 202,
            "owner_id": 222,
            "title": "Newer VK",
            "artist": "Artist A",
            "duration": 200,
            "url": "https://cdn.test/202.mp3",
            "date": 1780000000,
        },
        {
            "id": 201,
            "owner_id": 222,
            "title": "Older VK",
            "artist": "Artist B",
            "duration": 180,
            "url": "https://cdn.test/201.mp3",
            "date": 1770000000,
        },
    ]

    with patch("services.music.vk.make_request") as mock_req:
        mock_req.return_value = SimpleNamespace(data={"count": 2, "items": raw_items})
        res = adapter.sync_user_favorites(account_id="222")

    assert res is not None
    items, latest_id, latest_added, total, is_full = res
    assert is_full is True
    assert total == 2
    assert latest_id == "222_202"
    assert latest_added == "2026-05-28T20:26:40+00:00"
    assert [(t.service_id, ts) for t, ts in items] == [
        ("222_202", "2026-05-28T20:26:40+00:00"),
        ("222_201", "2026-02-02T02:40:00+00:00"),
    ]

    # Fast-path when unchanged
    with patch("services.music.vk.make_request") as mock_req:
        mock_req.return_value = SimpleNamespace(data={"count": 2, "items": raw_items})
        res2 = adapter.sync_user_favorites(
            known_latest_track_id=latest_id,
            known_latest_added_at=latest_added,
            known_total=2,
            account_id="222",
        )
    assert res2 == ([], latest_id, latest_added, 2, False)

    # Incremental sync when a new track is added
    newest = {
        "id": 203,
        "owner_id": 222,
        "title": "Brand New VK",
        "artist": "Artist C",
        "duration": 210,
        "url": "https://cdn.test/203.mp3",
        "date": 1785000000,
    }
    with patch("services.music.vk.make_request") as mock_req:
        mock_req.return_value = SimpleNamespace(data={"count": 3, "items": [newest, *raw_items]})
        res3 = adapter.sync_user_favorites(
            known_latest_track_id=latest_id,
            known_latest_added_at=latest_added,
            known_total=2,
            account_id="222",
        )
    assert res3 is not None
    items3, latest_id3, latest_added3, total3, is_full3 = res3
    assert is_full3 is False
    assert total3 == 3
    assert latest_id3 == "222_203"
    assert latest_added3 == "2026-07-25T17:20:00+00:00"
    assert [(t.service_id, ts) for t, ts in items3] == [
        ("222_203", "2026-07-25T17:20:00+00:00"),
    ]
