import { useEffect, useMemo, useState } from "react";
import TrackRow from "../entities/TrackRow.tsx";
import PlaylistCover from "../entities/PlaylistCover.tsx";
import { PlaylistCardSkeleton, TrackListSkeleton } from "../entities/Skeleton.tsx";
import PlaylistView from "./PlaylistView.tsx";
import { searchMusic } from "../shared/api.ts";
import { useAppContext } from "../shared/AppContext.tsx";
import { coverUrl } from "../shared/coverTemplates.ts";
import { trackCount } from "../shared/format.ts";
import { trackFromFile, trackFromRead } from "../shared/music/convert.ts";
import { getServiceName } from "../shared/music/services.ts";
import { addSavedAlbum, isAlbumSaved, removeSavedAlbum, useSavedAlbums } from "../shared/savedAlbums.ts";
import { getFreshSearchCache, getSearchCacheKey, inFlightSearchRequests, setSearchCache } from "../shared/searchCache.ts";
import { showToast } from "../shared/toast.ts";
import type { AlbumRead, ArtistRead, PlaylistSearchResult, SearchType, ServiceError, ServiceId } from "../shared/music/types.ts";
import type { LibraryPlaylist } from "../shared/usePlaylists.ts";
import type { SearchCollectionRef, SearchFilter } from "../shared/route.ts";
import type { Service, Track, UserFile } from "../shared/types.ts";
import PlayIcon from "../shared/icons/play.svg?react";
import PlusIcon from "../shared/icons/plus.svg?react";

type SearchResultsProps = {
    query: string
    filter?: SearchFilter
    onFilterChange?: (filter: SearchFilter) => void
    selectedCollectionRef?: SearchCollectionRef | null
    onSelectCollection?: (collection: SearchCollectionRef | null) => void
    currentTrack: Track
    services: Service[]
    searchServices: ServiceId[]
    files: UserFile[]
    onPlay: (track: Track, queue: Track[]) => void
    onClose: () => void
    onOpenSources: () => void
}

const FILTER_OPTIONS: { id: SearchFilter; label: string; types: SearchType[] }[] = [
    { id: "all", label: "Всё", types: ["track", "album", "artist", "playlist"] },
    { id: "track", label: "Треки", types: ["track"] },
    { id: "album", label: "Альбомы", types: ["album"] },
    { id: "artist", label: "Исполнители", types: ["artist"] },
    { id: "playlist", label: "Плейлисты", types: ["playlist"] },
];

const SERVICE_CODES: Record<string, string> = {
    yandex: "ЯМ",
    youtube: "YT",
    vk: "VK",
    spotify: "SP",
    soundcloud: "SC",
    local: "ФАЙЛ",
};

const PAGE_SIZE = 20;
const PREVIEW_TRACKS_LIMIT = 8;
const PREVIEW_CARDS_LIMIT = 12;

function albumToLibraryPlaylist(album: AlbumRead): LibraryPlaylist {
    const subtitleParts = [album.subtitle || album.artist || "Альбом"];
    return {
        id: `album:${album.service}:${album.service_id}`,
        kind: "album",
        service: album.service,
        serviceId: album.service_id,
        name: album.title,
        subtitle: subtitleParts.filter(Boolean).join(" · "),
        tracks: album.tracks ? album.tracks.map(trackFromRead) : null,
        tracksCount: album.tracks_count ?? 0,
        duration: 0,
        cover: coverUrl(album.cover || album.artwork_url || undefined) || undefined,
        covers: [],
        externalUrl: album.external_url ?? undefined,
    };
}

function playlistToLibraryPlaylist(playlist: PlaylistSearchResult): LibraryPlaylist {
    const countText = playlist.tracks_count ? trackCount(playlist.tracks_count) : null;
    const subtitleParts = [playlist.owner_name, countText];
    return {
        id: `service:${playlist.service}:${playlist.service_id}`,
        kind: "service",
        service: playlist.service,
        serviceId: playlist.service_id,
        name: playlist.name || playlist.title || "Плейлист",
        subtitle: subtitleParts.filter(Boolean).join(" · "),
        tracks: null,
        tracksCount: playlist.tracks_count ?? 0,
        duration: 0,
        cover: coverUrl(playlist.cover || playlist.artwork_url || undefined) || undefined,
        covers: [],
        externalUrl: playlist.external_url ?? undefined,
    };
}

function SearchResults({ query, filter: filterProp, onFilterChange, selectedCollectionRef = null, onSelectCollection, currentTrack, services, searchServices, files, onPlay, onClose, onOpenSources }: SearchResultsProps) {
    const { servicesReady, onOpenArtist } = useAppContext();
    const hasLinked = services.some((service) => service.linked);
    const hasConnected = services.some((service) => service.online);
    const noSearchServiceSelected = servicesReady && hasConnected && searchServices.length === 0;
    const cacheKey = getSearchCacheKey(query, hasConnected, searchServices);
    const initialCached = !servicesReady || noSearchServiceSelected ? null : getFreshSearchCache(cacheKey);

    const [localFilter, setLocalFilter] = useState<SearchFilter>("all");
    const filter = filterProp ?? localFilter;
    const setFilter = onFilterChange ?? setLocalFilter;
    const [remoteTracks, setRemoteTracks] = useState<Track[]>(() => initialCached?.tracks ?? []);
    const [albums, setAlbums] = useState<AlbumRead[]>(() => initialCached?.albums ?? []);
    const [artists, setArtists] = useState<ArtistRead[]>(() => initialCached?.artists ?? []);
    const [playlists, setPlaylists] = useState<PlaylistSearchResult[]>(() => initialCached?.playlists ?? []);
    const [serviceErrors, setServiceErrors] = useState<ServiceError[]>(() => initialCached?.errors ?? []);
    const [offsets, setOffsets] = useState<Record<SearchFilter, number>>(
        () => initialCached?.offsets ?? { all: 0, track: 0, album: 0, artist: 0, playlist: 0 },
    );
    const [hasMoreByFilter, setHasMoreByFilter] = useState<Record<SearchFilter, boolean>>(
        () => initialCached?.hasMore ?? { all: false, track: false, album: false, artist: false, playlist: false },
    );
    const [error, setError] = useState("");
    const [isLoading, setIsLoading] = useState(!noSearchServiceSelected && initialCached === null);
    const [isLoadingMore, setIsLoadingMore] = useState(false);
    const savedAlbums = useSavedAlbums();
    const showLoading = !servicesReady || (isLoading && !noSearchServiceSelected);

    const ownTracks = useMemo(() => {
        const text = query.toLowerCase();
        return files
            .filter((file) => file.name.toLowerCase().includes(text) || file.artist.toLowerCase().includes(text))
            .map(trackFromFile);
    }, [files, query]);

    const tracks = useMemo(() => [...ownTracks, ...remoteTracks], [ownTracks, remoteTracks]);

    useEffect(() => {
        if (!servicesReady || noSearchServiceSelected || getFreshSearchCache(cacheKey) !== null) {
            return;
        }
        let isActual = true;

        let request = inFlightSearchRequests.get(cacheKey);
        if (!request) {
            request = searchMusic({
                query,
                services: hasConnected ? searchServices : undefined,
                types: ["track", "album", "artist", "playlist"],
                limit: PAGE_SIZE,
                offset: 0,
            }).finally(() => {
                inFlightSearchRequests.delete(cacheKey);
            });
            inFlightSearchRequests.set(cacheKey, request);
        }

        request
            .then((result) => {
                if (!isActual) {
                    return;
                }
                const nextTracks = result.tracks.map(trackFromRead);
                const nextAlbums = result.albums ?? [];
                const nextArtists = result.artists ?? [];
                const nextPlaylists = result.playlists ?? [];
                const more = Boolean(result.has_more);
                const nextOffsets: Record<SearchFilter, number> = { all: 0, track: 0, album: 0, artist: 0, playlist: 0 };
                const nextHasMore: Record<SearchFilter, boolean> = {
                    all: more,
                    track: more && result.tracks.length >= PAGE_SIZE,
                    album: more && nextAlbums.length >= PAGE_SIZE,
                    artist: more && nextArtists.length >= PAGE_SIZE,
                    playlist: more && nextPlaylists.length >= PAGE_SIZE,
                };

                setSearchCache(cacheKey, {
                    tracks: nextTracks,
                    albums: nextAlbums,
                    artists: nextArtists,
                    playlists: nextPlaylists,
                    errors: result.errors,
                    offsets: nextOffsets,
                    hasMore: nextHasMore,
                    timestamp: Date.now(),
                });

                setError("");
                setRemoteTracks(nextTracks);
                setAlbums(nextAlbums);
                setArtists(nextArtists);
                setPlaylists(nextPlaylists);
                setServiceErrors(result.errors);
                setOffsets(nextOffsets);
                setHasMoreByFilter(nextHasMore);
            })
            .catch((err) => {
                if (!isActual) {
                    return;
                }
                setRemoteTracks([]);
                setAlbums([]);
                setArtists([]);
                setPlaylists([]);
                setServiceErrors([]);
                setHasMoreByFilter({ all: false, track: false, album: false, artist: false, playlist: false });
                setError(err instanceof Error ? err.message : "Не удалось выполнить поиск");
            })
            .finally(() => {
                if (isActual) {
                    setIsLoading(false);
                }
            });

        return () => {
            isActual = false;
        };
    }, [cacheKey, query, servicesReady, hasConnected, noSearchServiceSelected, searchServices]);

    const handleLoadMore = async () => {
        const activeOption = FILTER_OPTIONS.find((item) => item.id === filter) ?? FILTER_OPTIONS[0];
        if (isLoadingMore || !hasMoreByFilter[filter] || noSearchServiceSelected) {
            return;
        }
        const nextOffset = offsets[filter] + PAGE_SIZE;
        setIsLoadingMore(true);
        try {
            const result = await searchMusic({
                query,
                services: hasConnected ? searchServices : undefined,
                types: activeOption.types,
                limit: PAGE_SIZE,
                offset: nextOffset,
            });
            const freshTracks = result.tracks.map(trackFromRead);
            const seenTracks = new Set(remoteTracks.map((t) => t.id));
            const mergedTracks = [...remoteTracks, ...freshTracks.filter((t) => !seenTracks.has(t.id))];

            const seenAlbums = new Set(albums.map((a) => `${a.service}:${a.service_id}`));
            const mergedAlbums = [...albums, ...(result.albums ?? []).filter((a) => !seenAlbums.has(`${a.service}:${a.service_id}`))];

            const seenArtists = new Set(artists.map((a) => `${a.service}:${a.service_id}`));
            const mergedArtists = [...artists, ...(result.artists ?? []).filter((a) => !seenArtists.has(`${a.service}:${a.service_id}`))];

            const seenPlaylists = new Set(playlists.map((p) => `${p.service}:${p.service_id}`));
            const mergedPlaylists = [...playlists, ...(result.playlists ?? []).filter((p) => !seenPlaylists.has(`${p.service}:${p.service_id}`))];

            const nextOffsets = { ...offsets, [filter]: nextOffset };
            const nextHasMore = { ...hasMoreByFilter, [filter]: Boolean(result.has_more) };

            setSearchCache(cacheKey, {
                tracks: mergedTracks,
                albums: mergedAlbums,
                artists: mergedArtists,
                playlists: mergedPlaylists,
                errors: result.errors,
                offsets: nextOffsets,
                hasMore: nextHasMore,
                timestamp: Date.now(),
            });

            setRemoteTracks(mergedTracks);
            setAlbums(mergedAlbums);
            setArtists(mergedArtists);
            setPlaylists(mergedPlaylists);
            setServiceErrors(result.errors);
            setOffsets(nextOffsets);
            setHasMoreByFilter(nextHasMore);
        } catch (err) {
            setError(err instanceof Error ? err.message : "Не удалось загрузить ещё");
        } finally {
            setIsLoadingMore(false);
        }
    };

    const selectedCollection = useMemo<LibraryPlaylist | null>(() => {
        if (!selectedCollectionRef) {
            return null;
        }
        if (selectedCollectionRef.kind === "album") {
            const found = albums.find(
                (a) => a.service === selectedCollectionRef.service && a.service_id === selectedCollectionRef.serviceId,
            );
            if (found) {
                return albumToLibraryPlaylist(found);
            }
            return {
                id: `album:${selectedCollectionRef.service}:${selectedCollectionRef.serviceId}`,
                kind: "album",
                service: selectedCollectionRef.service,
                serviceId: selectedCollectionRef.serviceId,
                name: "",
                subtitle: getServiceName(selectedCollectionRef.service),
                tracks: null,
                tracksCount: 0,
                duration: 0,
                covers: [],
            };
        }
        const found = playlists.find(
            (p) => p.service === selectedCollectionRef.service && p.service_id === selectedCollectionRef.serviceId,
        );
        if (found) {
            return playlistToLibraryPlaylist(found);
        }
        return {
            id: `service:${selectedCollectionRef.service}:${selectedCollectionRef.serviceId}`,
            kind: "service",
            service: selectedCollectionRef.service,
            serviceId: selectedCollectionRef.serviceId,
            name: "",
            subtitle: getServiceName(selectedCollectionRef.service),
            tracks: null,
            tracksCount: 0,
            duration: 0,
            covers: [],
        };
    }, [selectedCollectionRef, albums, playlists]);

    if (selectedCollection) {
        return (
            <PlaylistView
                key={selectedCollection.id}
                playlist={selectedCollection}
                services={services}
                currentTrackId={currentTrack.id}
                backLabel="← К РЕЗУЛЬТАТАМ ПОИСКА"
                onPlay={onPlay}
                onBack={() => onSelectCollection?.(null)}
                onRename={() => {}}
                onDelete={() => {}}
                onOpenSources={onOpenSources}
            />
        );
    }

    const totalCount = tracks.length + albums.length + artists.length + playlists.length;
    const counts: Record<SearchFilter, number> = {
        all: totalCount,
        track: tracks.length,
        album: albums.length,
        artist: artists.length,
        playlist: playlists.length,
    };

    const visibleTracks = filter === "all" ? tracks.slice(0, PREVIEW_TRACKS_LIMIT) : tracks;
    const visibleAlbums = filter === "all" ? albums.slice(0, PREVIEW_CARDS_LIMIT) : albums;
    const visibleArtists = filter === "all" ? artists.slice(0, PREVIEW_CARDS_LIMIT) : artists;
    const visiblePlaylists = filter === "all" ? playlists.slice(0, PREVIEW_CARDS_LIMIT) : playlists;

    const showTracks = (filter === "all" || filter === "track") && visibleTracks.length > 0;
    const showAlbums = (filter === "all" || filter === "album") && visibleAlbums.length > 0;
    const showArtists = (filter === "all" || filter === "artist") && visibleArtists.length > 0;
    const showPlaylists = (filter === "all" || filter === "playlist") && visiblePlaylists.length > 0;
    const isEmpty = !showAlbums && !showArtists && !showPlaylists && !showTracks;
    const hasAnyInOtherFilters = isEmpty && totalCount > 0;

    return (
        <section className="section search-results">
            <div className="section-header">
                <h2>Поиск: «{query}»</h2>
                <button className="section-link search-close" onClick={onClose}>← НАЗАД</button>
            </div>

            <div className="search-filters" role="tablist" aria-label="Фильтр результатов поиска">
                {FILTER_OPTIONS.map((option) => {
                    const count = counts[option.id];
                    const isMuted = !showLoading && option.id !== "all" && count === 0;
                    return (
                        <button
                            key={option.id}
                            type="button"
                            role="tab"
                            aria-selected={filter === option.id}
                            className={[
                                "search-filter",
                                filter === option.id ? "active" : "",
                                isMuted ? "muted" : "",
                            ].filter(Boolean).join(" ")}
                            onClick={() => setFilter(option.id)}
                        >
                            <span>{option.label}</span>
                            {!showLoading && <span className="search-filter-count">{count}</span>}
                        </button>
                    );
                })}
            </div>

            {!hasLinked && (
                <p className="search-note">
                    Аккаунты не привязаны — ищем в общем каталоге.{" "}
                    <button className="link-button" onClick={onOpenSources}>Привязать аккаунты</button>
                </p>
            )}

            {hasLinked && !hasConnected && (
                <p className="search-note">
                    Все ваши сервисы выключены — ищем в общем каталоге.{" "}
                    <button className="link-button" onClick={onOpenSources}>Открыть источники</button>
                </p>
            )}

            {showLoading && (
                filter === "album" || filter === "playlist"
                    ? <div className="playlist-grid">{[0, 1, 2, 3, 4, 5].map((i) => <PlaylistCardSkeleton key={i} index={i}/>)}</div>
                    : <TrackListSkeleton count={6} label="Ищем треки, альбомы и плейлисты"/>
            )}

            {!showLoading && error && <p className="search-note error">{error}</p>}

            {!showLoading && !error && noSearchServiceSelected && (
                <p className="search-note">Выберите хотя бы один сервис в строке поиска</p>
            )}

            {!showLoading && !error && !noSearchServiceSelected && isEmpty && (
                <div className="search-empty">
                    <p className="search-note">
                        {hasAnyInOtherFilters
                            ? `В разделе «${FILTER_OPTIONS.find((f) => f.id === filter)?.label}» ничего не нашлось.`
                            : "Ничего не нашлось."}
                    </p>
                    {hasAnyInOtherFilters && (
                        <button type="button" className="button outline-light small" onClick={() => setFilter("all")}>
                            Показать все результаты ({totalCount})
                        </button>
                    )}
                </div>
            )}

            {!showLoading && showTracks && (
                <div className="search-group appear">
                    <div className="search-group-header">
                        <h2>Треки</h2>
                        {filter === "all" && tracks.length > PREVIEW_TRACKS_LIMIT && (
                            <button type="button" className="link-plain section-link" onClick={() => setFilter("track")}>
                                ВСЕ ТРЕКИ ({tracks.length}) →
                            </button>
                        )}
                    </div>
                    <ol className="track-list">
                        {visibleTracks.map((track, index) => (
                            <TrackRow
                                key={track.id}
                                track={track}
                                number={index + 1}
                                isPlaying={track.id === currentTrack.id}
                                services={services}
                                onPlay={(item) => onPlay(item, tracks)}
                            />
                        ))}
                    </ol>
                </div>
            )}

            {!showLoading && showArtists && (
                <div className="search-group appear">
                    <div className="search-group-header">
                        <h2>Исполнители</h2>
                        {filter === "all" && artists.length > PREVIEW_CARDS_LIMIT && (
                            <button type="button" className="link-plain section-link" onClick={() => setFilter("artist")}>
                                ВСЕ ИСПОЛНИТЕЛИ ({artists.length}) →
                            </button>
                        )}
                    </div>
                    <div className="artist-grid">
                        {visibleArtists.map((artist) => {
                            const avatar = coverUrl(artist.artwork_url || artist.cover);
                            return (
                                <button
                                    key={artist.service + ":" + artist.service_id}
                                    type="button"
                                    className="artist-card"
                                    onClick={() => onOpenArtist({
                                        service: artist.service,
                                        serviceId: artist.service_id,
                                        name: artist.name,
                                    })}
                                >
                                    <span className="artist-card-avatar">
                                        {avatar ? (
                                            <img src={avatar} alt="" loading="lazy"/>
                                        ) : (
                                            <span className="artist-avatar-fallback" aria-hidden="true">{artist.name[0]?.toUpperCase() ?? "?"}</span>
                                        )}
                                    </span>
                                    <span className="artist-card-name">{artist.name}</span>
                                    <span className="playlist-card-subtitle search-card-meta artist-card-meta">
                                        <span>Исполнитель</span>
                                        {artist.sources.map((source) => {
                                            const badge = SERVICE_CODES[source] ?? source.toUpperCase();
                                            return (
                                                <span className="tag" title={getServiceName(source)}>{badge}</span>
                                            );
                                        })}
                                    </span>
                                </button>
                            );
                        })}
                    </div>
                </div>
            )}

            {!showLoading && showAlbums && (
                <div className="search-group appear">
                    <div className="search-group-header">
                        <h2>Альбомы</h2>
                        {filter === "all" && albums.length > PREVIEW_CARDS_LIMIT && (
                            <button type="button" className="link-plain section-link" onClick={() => setFilter("album")}>
                                ВСЕ АЛЬБОМЫ ({albums.length}) →
                            </button>
                        )}
                    </div>
                    <div className="search-cards-grid">
                        {visibleAlbums.map((album) => {
                            const card = albumToLibraryPlaylist(album);
                            const badge = SERVICE_CODES[album.service] ?? album.service.toUpperCase();
                            const saved = isAlbumSaved(savedAlbums, album.service, album.service_id);
                            return (
                                <div key={card.id} className="search-card-wrap">
                                    <button
                                        type="button"
                                        className="playlist-card search-card"
                                        onClick={() => onSelectCollection?.({
                                            kind: "album",
                                            service: album.service,
                                            serviceId: album.service_id,
                                        })}
                                    >
                                        <div className="search-card-cover">
                                            <PlaylistCover playlist={card} size="card"/>
                                            <span className="search-card-play" aria-hidden="true">
                                                <PlayIcon width={18} height={18}/>
                                            </span>
                                        </div>
                                        <span className="playlist-card-title">{card.name}</span>
                                        <span className="playlist-card-subtitle search-card-meta">{card.subtitle && <span>{card.subtitle}</span>}<span className="tag" title={getServiceName(album.service)}>{badge}</span></span>
                                    </button>
                                    <button
                                        type="button"
                                        className={saved ? "search-card-save saved" : "search-card-save"}
                                        title={saved ? "Убрать альбом из медиатеки" : "Добавить альбом в медиатеку"}
                                        aria-label={saved ? "Убрать «" + album.title + "» из медиатеки" : "Добавить «" + album.title + "» в медиатеку"}
                                        onClick={() => {
                                            const action = saved
                                                ? removeSavedAlbum(album.service, album.service_id)
                                                    .then(() => showToast("Альбом убран из медиатеки"))
                                                : addSavedAlbum({
                                                    service: album.service,
                                                    service_id: album.service_id,
                                                    title: album.title,
                                                    subtitle: album.subtitle,
                                                    artist: album.artist,
                                                    year: album.year,
                                                    cover: album.cover || album.artwork_url || null,
                                                    tracks_count: album.tracks_count,
                                                    external_url: album.external_url,
                                                }).then(() => showToast("Альбом добавлен в медиатеку"));
                                            action.catch((err) => {
                                                showToast(err instanceof Error ? err.message : "Не удалось обновить медиатеку");
                                            });
                                        }}
                                    >
                                        {saved ? (
                                            <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                                                <path d="M5 12.5l4.5 4.5L19 7.5"/>
                                            </svg>
                                        ) : <PlusIcon width={18} height={18}/>}
                                    </button>
                                </div>
                            );
                        })}
                    </div>
                </div>
            )}

            {!showLoading && showPlaylists && (
                <div className="search-group appear">
                    <div className="search-group-header">
                        <h2>Плейлисты</h2>
                        {filter === "all" && playlists.length > PREVIEW_CARDS_LIMIT && (
                            <button type="button" className="link-plain section-link" onClick={() => setFilter("playlist")}>
                                ВСЕ ПЛЕЙЛИСТЫ ({playlists.length}) →
                            </button>
                        )}
                    </div>
                    <div className="search-cards-grid">
                        {visiblePlaylists.map((playlist) => {
                            const card = playlistToLibraryPlaylist(playlist);
                            const badge = SERVICE_CODES[playlist.service] ?? playlist.service.toUpperCase();
                            return (
                                <button
                                    key={card.id}
                                    type="button"
                                    className="playlist-card search-card"
                                    onClick={() => onSelectCollection?.({
                                        kind: "playlist",
                                        service: playlist.service,
                                        serviceId: playlist.service_id,
                                    })}
                                >
                                    <div className="search-card-cover">
                                        <PlaylistCover playlist={card} size="card"/>
                                        <span className="search-card-play" aria-hidden="true">
                                            <PlayIcon width={18} height={18}/>
                                        </span>
                                    </div>
                                    <span className="playlist-card-title">{card.name}</span>
                                    <span className="playlist-card-subtitle search-card-meta">{card.subtitle && <span>{card.subtitle}</span>}<span className="tag" title={getServiceName(playlist.service)}>{badge}</span></span>
                                </button>
                            );
                        })}
                    </div>
                </div>
            )}

            {!showLoading && hasMoreByFilter[filter] && (filter !== "all" || tracks.length <= PREVIEW_TRACKS_LIMIT) && (
                <div className="search-more">
                    <button
                        type="button"
                        className="button outline-light"
                        onClick={handleLoadMore}
                        disabled={isLoadingMore}
                    >
                        {isLoadingMore ? "Загружаем…" : "Показать ещё"}
                    </button>
                </div>
            )}

            {!showLoading && serviceErrors.map((item) => (
                <p key={item.service} className="search-note error">
                    {getServiceName(item.service)}: {item.message}
                </p>
            ))}
        </section>
    )
}

export default SearchResults
