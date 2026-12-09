from __future__ import annotations

from typing import Annotated

from pydantic import BeforeValidator, StringConstraints

from services.music.dto import SearchType, Service


def _parse_service(value: str | Service) -> Service:
    if isinstance(value, Service):
        return value
    cleaned = value.strip().lower()
    if not cleaned or len(cleaned) > 50:
        raise ValueError("Некорректный музыкальный сервис")
    try:
        return Service(cleaned)
    except ValueError as exc:
        raise ValueError("Неизвестный музыкальный сервис") from exc


def _parse_service_list(value: str | list[str | Service] | None) -> list[Service] | None:
    if value is None:
        return None
    raw_items: list[str | Service] = (
        list(value.split(","))
        if isinstance(value, str)
        else [part for item in value for part in (item.split(",") if isinstance(item, str) else [item])]
    )
    items = [_parse_service(part) for part in raw_items if not isinstance(part, str) or part.strip()]
    return items or None


_SEARCH_TYPE_ALIASES: dict[str, SearchType] = {
    "track": SearchType.TRACK,
    "tracks": SearchType.TRACK,
    "album": SearchType.ALBUM,
    "albums": SearchType.ALBUM,
    "artist": SearchType.ARTIST,
    "artists": SearchType.ARTIST,
    "playlist": SearchType.PLAYLIST,
    "playlists": SearchType.PLAYLIST,
}


def _parse_search_types(
    value: str | list[str | SearchType] | set[SearchType] | frozenset[SearchType] | None,
) -> frozenset[SearchType]:
    if value is None:
        return frozenset({SearchType.TRACK})
    if isinstance(value, (set, frozenset)):
        return frozenset(value) or frozenset({SearchType.TRACK})
    raw_items: list[str | SearchType] = (
        list(value.split(","))
        if isinstance(value, str)
        else [part for item in value for part in (item.split(",") if isinstance(item, str) else [item])]
    )
    parsed: set[SearchType] = set()
    for item in raw_items:
        if isinstance(item, SearchType):
            parsed.add(item)
        elif resolved := _SEARCH_TYPE_ALIASES.get(item.strip().lower()):
            parsed.add(resolved)
    return frozenset(parsed) or frozenset({SearchType.TRACK})


ServiceName = Annotated[Service, BeforeValidator(_parse_service)]
ServiceListParam = Annotated[list[Service] | None, BeforeValidator(_parse_service_list)]
SearchTypeSetParam = Annotated[frozenset[SearchType], BeforeValidator(_parse_search_types)]

ServiceId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=255),
]
