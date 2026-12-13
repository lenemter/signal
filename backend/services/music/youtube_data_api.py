import contextlib
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import httpx

from .dto import PlaybackDTO, PlaybackKind, PlaylistDTO, Service, TrackDTO

log = logging.getLogger(__name__)

_API = "https://www.googleapis.com/youtube/v3"
_TOKEN_URL = "https://oauth2.googleapis.com/token"
_WEB_URL = "https://music.youtube.com"
_PAGE_SIZE = 50
_MUSIC_CATEGORY_ID = "10"
_SHORTS_URL = "https://www.youtube.com/shorts"
_token_cache: dict[str, tuple[str, float]] = {}
_shorts_cache: dict[str, bool] = {}
_DURATION_RE = re.compile(r"^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$")


class YouTubeDataApiError(Exception):
    pass


def _parse_iso_duration_ms(value: Any) -> int | None:
    if not isinstance(value, str):
        return None
    m = _DURATION_RE.match(value)
    if not m:
        return None
    days, hours, minutes, seconds = (int(x) if x else 0 for x in m.groups())
    return ((days * 24 + hours) * 3600 + minutes * 60 + seconds) * 1000


def _best_thumbnail(thumbs: Any) -> str | None:
    if not isinstance(thumbs, dict):
        return None
    for size in ("maxres", "standard", "high", "medium", "default"):
        url = (thumbs.get(size) or {}).get("url")
        if isinstance(url, str) and url.startswith("http"):
            return url
    return None


def _artist_from_channel(title: Any) -> tuple[str, ...]:
    name = str(title or "").removesuffix(" - Topic").strip()
    return (name,) if name else ()


def _has_shorts_tag(video: dict[str, Any]) -> bool:
    title = str((video.get("snippet") or {}).get("title") or "")
    return "#shorts" in title.lower()


def _is_music_video(video: dict[str, Any]) -> bool:
    """Return True for YouTube Music category (id '10') or Topic channel tracks."""
    if _has_shorts_tag(video):
        return False
    snippet = video.get("snippet") or {}
    channel_title = str(snippet.get("videoOwnerChannelTitle") or snippet.get("channelTitle") or "")
    is_topic = channel_title.endswith(" - Topic")
    category_id = snippet.get("categoryId")
    if category_id is not None:
        return str(category_id) == _MUSIC_CATEGORY_ID
    return is_topic


def _video_to_track(video: dict[str, Any]) -> TrackDTO | None:
    vid = video.get("id")
    snippet = video.get("snippet") or {}
    title = snippet.get("title")
    if not isinstance(vid, str) or not title:
        return None
    status = video.get("status") or {}
    is_playable = status.get("embeddable", True) is not False and status.get("privacyStatus") != "private"
    return TrackDTO(
        service=Service.YOUTUBE,
        service_id=vid,
        title=str(title),
        artists=_artist_from_channel(snippet.get("videoOwnerChannelTitle") or snippet.get("channelTitle")),
        is_playable=is_playable,
        duration_ms=_parse_iso_duration_ms((video.get("contentDetails") or {}).get("duration")),
        playback=PlaybackDTO(kind=PlaybackKind.YOUTUBE_IFRAME, ref=vid) if is_playable else None,
        external_url=f"{_WEB_URL}/watch?v={vid}",
        artwork_url=_best_thumbnail(snippet.get("thumbnails")),
    )


def _playlist_to_dto(item: dict[str, Any], tracks: tuple[TrackDTO, ...] | None = None) -> PlaylistDTO | None:
    pid = item.get("id")
    snippet = item.get("snippet") or {}
    title = snippet.get("title")
    if not isinstance(pid, str) or not title:
        return None
    count = (item.get("contentDetails") or {}).get("itemCount")
    return PlaylistDTO(
        service=Service.YOUTUBE,
        service_id=pid,
        title=str(title),
        description=snippet.get("description") or None,
        owner_name=snippet.get("channelTitle") or None,
        tracks_count=count if isinstance(count, int) else (len(tracks) if tracks is not None else None),
        artwork_url=_best_thumbnail(snippet.get("thumbnails")),
        external_url=f"{_WEB_URL}/playlist?list={pid}",
        tracks=tracks,
    )


class YouTubeDataApi:

    def __init__(self, token: dict[str, Any], client_id: str, client_secret: str, timeout: float = 15.0) -> None:
        self._refresh_token = token.get("refresh_token")
        cached = _token_cache.get(self._refresh_token or "")
        self._access_token: str | None = cached[0] if cached else None
        self._expires_at = cached[1] if cached else 0.0
        self._client_id = client_id
        self._client_secret = client_secret
        self._http = httpx.Client(timeout=timeout)

    def _refresh(self) -> str:
        if not self._refresh_token:
            raise YouTubeDataApiError("Нет refresh token — привяжите YouTube заново")
        resp = self._http.post(_TOKEN_URL, data={
            "client_id": self._client_id,
            "client_secret": self._client_secret,
            "refresh_token": self._refresh_token,
            "grant_type": "refresh_token",
        })
        if resp.status_code != 200:
            raise YouTubeDataApiError(f"Google не обновил доступ (HTTP {resp.status_code}) — привяжите YouTube заново")
        data = resp.json()
        self._access_token = data["access_token"]
        self._expires_at = time.time() + int(data.get("expires_in", 3600)) - 60
        _token_cache[self._refresh_token] = (self._access_token, self._expires_at)
        return self._access_token

    def _token(self) -> str:
        if not self._access_token or time.time() >= self._expires_at:
            return self._refresh()
        return self._access_token

    def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        for attempt in range(2):
            resp = self._http.get(f"{_API}/{path}", params=params, headers={"Authorization": f"Bearer {self._token()}"})
            if resp.status_code == 401 and attempt == 0:
                self._refresh()
                continue
            if resp.status_code != 200:
                reason = ""
                with contextlib.suppress(ValueError, KeyError, IndexError, TypeError):
                    reason = resp.json()["error"]["errors"][0]["reason"]
                raise YouTubeDataApiError(f"YouTube Data API: HTTP {resp.status_code} {reason}".strip())
            return resp.json()
        raise YouTubeDataApiError("YouTube Data API: доступ не обновился")

    def _paginate(self, path: str, params: dict[str, Any], limit: int | None) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        page_token: str | None = None
        while limit is None or len(items) < limit:
            page = self._get(path, {**params, "maxResults": _PAGE_SIZE, **({"pageToken": page_token} if page_token else {})})
            items.extend(i for i in page.get("items") or [] if isinstance(i, dict))
            page_token = page.get("nextPageToken")
            if not page_token:
                break
        return items if limit is None else items[:limit]

    def _videos(self, video_ids: list[str]) -> list[dict[str, Any]]:
        by_id: dict[str, dict[str, Any]] = {}
        for start in range(0, len(video_ids), _PAGE_SIZE):
            chunk = video_ids[start:start + _PAGE_SIZE]
            page = self._get("videos", {"part": "snippet,contentDetails,status", "id": ",".join(chunk), "maxResults": _PAGE_SIZE})
            for video in page.get("items") or []:
                if isinstance(video, dict) and isinstance(video.get("id"), str):
                    by_id[video["id"]] = video
        return [by_id[v] for v in video_ids if v in by_id]

    def user_playlists(self, limit: int | None = None) -> list[PlaylistDTO]:
        try:
            items = self._paginate("playlists", {"part": "snippet,contentDetails", "mine": "true"}, limit)
        except YouTubeDataApiError as e:
            if "channelNotFound" in str(e) or "404" in str(e):
                log.warning("YouTube account has no channel — no playlists to show")
                return []
            raise
        return [p for i in items if (p := _playlist_to_dto(i)) is not None]

    def _is_short_video(self, video_id: str, client: httpx.Client | None = None) -> bool:
        """Detect YouTube Shorts via `HEAD /shorts/<id>` (200 = Short, 303 -> /watch = regular video)."""
        cached = _shorts_cache.get(video_id)
        if cached is not None:
            return cached
        try:
            http = client or self._http
            resp = http.head(
                f"{_SHORTS_URL}/{video_id}",
                cookies={"SOCS": "CAI"},
                follow_redirects=False,
                timeout=5.0,
            )
        except httpx.HTTPError:
            return False
        if resp.status_code == 200:
            is_short = True
        elif resp.status_code in (301, 302, 303, 307, 308) and "/watch" in (resp.headers.get("location") or ""):
            is_short = False
        else:
            return False
        if len(_shorts_cache) > 10_000:
            _shorts_cache.clear()
        _shorts_cache[video_id] = is_short
        return is_short

    def _filter_out_shorts(self, videos: list[dict[str, Any]]) -> list[dict[str, Any]]:
        candidates = [v for v in videos if not _has_shorts_tag(v) and isinstance(v.get("id"), str)]
        if not candidates:
            return []
        uncached = [str(v["id"]) for v in candidates if str(v["id"]) not in _shorts_cache]
        if uncached:
            with (
                httpx.Client(cookies={"SOCS": "CAI"}, follow_redirects=False, timeout=5.0) as client,
                ThreadPoolExecutor(max_workers=min(10, len(uncached))) as pool,
            ):
                list(pool.map(lambda vid: self._is_short_video(vid, client), uncached))
        return [v for v in candidates if not self._is_short_video(str(v["id"]))]

    def liked_tracks(self, limit: int | None = 50) -> list[TrackDTO]:
        try:
            entries = self._paginate("playlistItems", {"part": "contentDetails", "playlistId": "LM"}, None)
        except YouTubeDataApiError as e:
            if "playlistNotFound" in str(e) or "404" in str(e):
                return []
            raise
        video_ids = [vid for e in entries if isinstance(vid := (e.get("contentDetails") or {}).get("videoId"), str)]
        videos = self._filter_out_shorts(self._videos(video_ids))
        tracks = [t for v in videos if (t := _video_to_track(v)) is not None]
        return tracks if limit is None else tracks[:limit]

    def sync_liked_tracks(
        self,
        known_latest_added_at: str | None = None,
        known_total: int | None = None,
        max_items: int = 5000,
    ) -> tuple[list[tuple[TrackDTO, str | None]], str | None, int | None, bool]:
        """Incrementally sync YouTube Music 'Liked Music' (`LM`) playlist, excluding Shorts.

        Requests `snippet,contentDetails` (same 1 quota unit as `contentDetails`) so each
        liked video carries its playlist addition timestamp (`snippet.publishedAt`).
        Stores `"{video_id}|{publishedAt}"` (or `video_id` if timestamp is absent) in
        `latest_added_at` so subsequent checks only need 1 API call when unchanged, while
        legacy video-id-only markers trigger a one-time backfill of timestamps.
        """
        try:
            first_page = self._get(
                "playlistItems",
                {"part": "snippet,contentDetails", "playlistId": "LM", "maxResults": _PAGE_SIZE},
            )
        except YouTubeDataApiError as e:
            if "playlistNotFound" in str(e) or "404" in str(e):
                return ([], None, 0, True)
            raise

        first_items = first_page.get("items") or []
        page_info = first_page.get("pageInfo") or {}
        remote_total = page_info.get("totalResults") if isinstance(page_info.get("totalResults"), int) else None
        first_vid: str | None = None
        first_published_at: str | None = None
        if first_items and isinstance(first_items[0], dict):
            raw_vid = (first_items[0].get("contentDetails") or {}).get("videoId")
            if isinstance(raw_vid, str):
                first_vid = raw_vid
            raw_pub = (first_items[0].get("snippet") or {}).get("publishedAt")
            if isinstance(raw_pub, str) and raw_pub.strip():
                first_published_at = raw_pub.strip()

        first_marker = (
            f"{first_vid}|{first_published_at}"
            if first_vid and first_published_at
            else first_vid
        )

        # Fast-path: top liked track (with timestamp format) and total count unchanged
        if (
            known_latest_added_at
            and first_marker == known_latest_added_at
            and remote_total is not None
            and remote_total == known_total
        ):
            return ([], known_latest_added_at, remote_total, False)

        # If timestamps are now available but the stored marker predates timestamps,
        # perform a full sync once so existing rows get their `added_at` backfilled.
        needs_timestamp_backfill = bool(
            first_published_at and known_latest_added_at and "|" not in known_latest_added_at
        )
        known_vid = known_latest_added_at.split("|", 1)[0] if known_latest_added_at else None
        is_incremental = bool(
            known_vid
            and not needs_timestamp_backfill
            and (known_total is None or remote_total is None or remote_total >= known_total)
        )

        new_video_ids: list[str] = []
        added_at_by_vid: dict[str, str | None] = {}
        page: dict[str, Any] = first_page
        pages_scanned = 0
        while True:
            pages_scanned += 1
            page_items = page.get("items") or []
            reached_known = False
            for entry in page_items:
                if not isinstance(entry, dict):
                    continue
                vid = (entry.get("contentDetails") or {}).get("videoId")
                if not isinstance(vid, str):
                    continue
                if is_incremental and known_vid and vid == known_vid:
                    reached_known = True
                    break
                raw_pub = (entry.get("snippet") or {}).get("publishedAt")
                pub_at = raw_pub.strip() if isinstance(raw_pub, str) and raw_pub.strip() else None
                new_video_ids.append(vid)
                added_at_by_vid.setdefault(vid, pub_at)
                if len(new_video_ids) >= max_items:
                    break

            page_token = page.get("nextPageToken")
            if reached_known or not page_token or len(new_video_ids) >= max_items:
                break
            page = self._get(
                "playlistItems",
                {
                    "part": "snippet,contentDetails",
                    "playlistId": "LM",
                    "maxResults": _PAGE_SIZE,
                    "pageToken": page_token,
                },
            )

        videos = self._filter_out_shorts(self._videos(new_video_ids))
        collected: list[tuple[TrackDTO, str | None]] = [
            (track, added_at_by_vid.get(track.service_id))
            for video in videos
            if (track := _video_to_track(video)) is not None
        ]

        log.info(
            "YouTube LM sync (incremental=%s): scanned %d items across %d pages, kept %d tracks (remote_total=%s)",
            is_incremental,
            len(new_video_ids),
            pages_scanned,
            len(collected),
            remote_total,
        )
        return (collected[:max_items], first_marker, remote_total, not is_incremental)

    def playlist(self, playlist_id: str, limit: int | None = 200) -> PlaylistDTO | None:
        meta = self._get("playlists", {"part": "snippet,contentDetails", "id": playlist_id, "maxResults": 1})
        meta_items = [i for i in meta.get("items") or [] if isinstance(i, dict)]
        if not meta_items:
            return None
        entries = self._paginate("playlistItems", {"part": "contentDetails", "playlistId": playlist_id}, limit)
        video_ids = [vid for e in entries if isinstance(vid := (e.get("contentDetails") or {}).get("videoId"), str)]
        videos = self._videos(video_ids)
        if playlist_id != "LM":
            videos = [v for v in videos if _is_music_video(v)]
        videos = self._filter_out_shorts(videos)
        tracks = tuple(t for v in videos if (t := _video_to_track(v)) is not None)
        return _playlist_to_dto(meta_items[0], tracks=tracks)
