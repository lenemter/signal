import { useCallback, useEffect, useMemo, useState } from "react";
import TrackRow from "../entities/TrackRow.tsx";
import { Skeleton, TrackListSkeleton } from "../entities/Skeleton.tsx";
import PlaylistCover from "../entities/PlaylistCover.tsx";
import { fetchServiceAlbum, fetchServicePlaylist } from "../shared/api.ts";
import { trackFromRead } from "../shared/music/convert.ts";
import { removeTrackFromPlaylist } from "../shared/playlists.ts";
import { markPlaylistPlayed } from "../shared/history.ts";
import { getTrackKey } from "../shared/favorites.ts";
import { formatLongTime, trackCount } from "../shared/format.ts";
import { getServiceName } from "../shared/music/services.ts";
import { addSavedAlbum, isAlbumSaved, removeSavedAlbum, useSavedAlbums } from "../shared/savedAlbums.ts";
import { showToast } from "../shared/toast.ts";
import { useVirtualWindow } from "../shared/useVirtualWindow.ts";
import type { LibraryPlaylist } from "../shared/usePlaylists.ts";
import type { Service, Track } from "../shared/types.ts";
import PlayIcon from "../shared/icons/play.svg?react";
import PlusIcon from "../shared/icons/plus.svg?react";
import SkeletonSwap from "../entities/SkeletonSwap.tsx";

type PlaylistViewProps = {
    playlist: LibraryPlaylist
    services: Service[]
    currentTrackId: string | null
    backLabel?: string
    onPlay: (track: Track, queue: Track[]) => void
    onBack: () => void
    onRename: () => void
    onDelete: () => void
    onOpenSources: () => void
}

const kindLabels = {
    liked: "АВТО ПЛЕЙЛИСТ",
    user: "ВАШ ПЛЕЙЛИСТ",
    service: "ПЛЕЙЛИСТ ИЗ СЕРВИСА",
    album: "АЛЬБОМ",
};

function keepRemoved(shown: Track[], current: Track[]) {
    const currentByKey = new Map(current.map((track) => [getTrackKey(track), track]));
    const shownKeys = new Set(shown.map(getTrackKey));
    const added = current.filter((track) => !shownKeys.has(getTrackKey(track)));
    const kept = shown.map((track) => currentByKey.get(getTrackKey(track)) ?? { ...track, liked: false });
    return [...added, ...kept];
}

function PlaylistView(props: PlaylistViewProps) {
    const { playlist, services, currentTrackId, backLabel = "← МЕДИАТЕКА", onBack, onRename, onDelete, onOpenSources } = props;
    const onPlayProp = props.onPlay;

    const [loadedTracks, setLoadedTracks] = useState<Track[] | null>(null);
    const [loadedMeta, setLoadedMeta] = useState<{
        name?: string
        subtitle?: string
        artist?: string | null
        year?: number | null
        cover?: string
        externalUrl?: string
        tracksCount?: number
    } | null>(null);
    const [isSavingAlbum, setIsSavingAlbum] = useState(false);
    const savedAlbums = useSavedAlbums();
    const isAlbum = playlist.kind === "album";
    const service = (playlist.kind === "service" || playlist.kind === "album") ? playlist.service : undefined;
    const serviceId = (playlist.kind === "service" || playlist.kind === "album") ? playlist.serviceId : undefined;
    const hasRemoteSource = Boolean(service && serviceId);
    const needsRemoteFetch = playlist.tracks === null && !playlist.unavailable && hasRemoteSource;
    const [isFetching, setIsFetching] = useState(needsRemoteFetch);
    const isLoading = playlist.tracks === null && !playlist.unavailable && (hasRemoteSource ? isFetching : true);
    const [error, setError] = useState("");
    const [likedShown, setLikedShown] = useState<Track[]>(playlist.tracks ?? []);
    const [likedSource, setLikedSource] = useState(playlist.tracks);

    useEffect(() => {
        if (!needsRemoteFetch || !service || !serviceId) {
            return;
        }
        let isCancelled = false;
        const loader = isAlbum ? fetchServiceAlbum(service, serviceId) : fetchServicePlaylist(service, serviceId);
        loader
            .then((data) => {
                if (!isCancelled) {
                    setLoadedTracks((data.tracks ?? []).map(trackFromRead));
                    setLoadedMeta({
                        name: "title" in data ? data.title : data.name,
                        subtitle: "subtitle" in data ? data.subtitle : undefined,
                        artist: "artist" in data ? data.artist : undefined,
                        year: "year" in data ? data.year : undefined,
                        cover: data.cover || data.artwork_url || undefined,
                        externalUrl: data.external_url ?? undefined,
                        tracksCount: data.tracks_count ?? undefined,
                    });
                }
            })
            .catch((err) => {
                if (!isCancelled) {
                    setError(err instanceof Error ? err.message : (isAlbum ? "Не удалось загрузить альбом" : "Не удалось загрузить плейлист"));
                }
            })
            .finally(() => {
                if (!isCancelled) {
                    setIsFetching(false);
                }
            });
        return () => {
            isCancelled = true;
        };
    }, [needsRemoteFetch, service, serviceId, isAlbum]);

    if (playlist.kind === "liked" && playlist.tracks !== likedSource) {
        setLikedSource(playlist.tracks);
        setLikedShown(keepRemoved(likedShown, playlist.tracks ?? []));
    }

    const tracks = useMemo(
        () => (playlist.kind === "liked" ? likedShown : (playlist.tracks ?? loadedTracks ?? [])),
        [playlist.kind, likedShown, playlist.tracks, loadedTracks],
    );
    const playable = useMemo(() => tracks.filter((track) => !track.unavailable), [tracks]);
    const unavailableCount = tracks.length - playable.length;
    const duration = useMemo(
        () => tracks.reduce((total, track) => total + (track.duration || 0), 0),
        [tracks],
    );
    const { listRef, start, end, paddingTop, paddingBottom } = useVirtualWindow(tracks.length);
    const visibleTracks = useMemo(() => tracks.slice(start, end), [tracks, start, end]);

    const onPlay = useCallback((track: Track, queue: Track[]) => {
        markPlaylistPlayed(playlist.id);
        onPlayProp(track, queue);
    }, [playlist.id, onPlayProp]);

    const handleRowPlay = useCallback((item: Track) => {
        onPlay(item, playable);
    }, [onPlay, playable]);

    const handleRemove = useMemo(() => {
        if (playlist.kind !== "user") {
            return undefined;
        }
        const playlistId = playlist.playlistId;
        return (item: Track) => {
            removeTrackFromPlaylist(playlistId, item).catch((err) => {
                showToast(err instanceof Error ? err.message : "Не удалось убрать трек");
            });
        };
    }, [playlist]);
    const resolvedCount = playlist.tracks
        ? tracks.length
        : (loadedTracks?.length ?? loadedMeta?.tracksCount ?? playlist.tracksCount);
    const isCountUnknown = (isLoading || Boolean(error)) && resolvedCount === 0;
    const meta = isCountUnknown ? [] : [trackCount(resolvedCount)];
    if (duration > 0) {
        meta.push(formatLongTime(Math.round(duration / 60)));
    }
    if (unavailableCount > 0) {
        meta.push(unavailableCount + " недоступно");
    }

    const serviceName = service ? getServiceName(service) : "";

    const displayPlaylist = useMemo(() => {
        if (!loadedMeta && loadedTracks === null) {
            return playlist;
        }
        return {
            ...playlist,
            name: playlist.name || loadedMeta?.name || playlist.name,
            cover: playlist.cover || loadedMeta?.cover || playlist.cover,
            externalUrl: playlist.externalUrl || loadedMeta?.externalUrl,
            tracks: loadedTracks ?? playlist.tracks,
            tracksCount: resolvedCount,
        };
    }, [playlist, loadedMeta, loadedTracks, resolvedCount]);

    const albumSaved = isAlbum && isAlbumSaved(savedAlbums, service, serviceId);

    const handleToggleSaveAlbum = async () => {
        if (!isAlbum || !service || !serviceId || isSavingAlbum) {
            return;
        }
        setIsSavingAlbum(true);
        try {
            if (albumSaved) {
                await removeSavedAlbum(service, serviceId);
                showToast("Альбом убран из медиатеки");
            } else {
                await addSavedAlbum({
                    service,
                    service_id: serviceId,
                    title: displayPlaylist.name || loadedMeta?.name || "Альбом",
                    subtitle: loadedMeta?.subtitle || displayPlaylist.subtitle,
                    artist: loadedMeta?.artist,
                    year: loadedMeta?.year,
                    cover: displayPlaylist.cover ?? null,
                    tracks_count: tracks.length || loadedMeta?.tracksCount || displayPlaylist.tracksCount,
                    external_url: displayPlaylist.externalUrl ?? null,
                });
                showToast("Альбом добавлен в медиатеку");
            }
        } catch (err) {
            showToast(err instanceof Error ? err.message : "Не удалось обновить медиатеку");
        } finally {
            setIsSavingAlbum(false);
        }
    };

    return (
        <section className="section library">
            <button className="link-plain section-link playlist-back" onClick={onBack}>{backLabel}</button>

            <div className="playlist-hero">
                <div className="playlist-hero-cover">
                    <PlaylistCover key={displayPlaylist.id + (displayPlaylist.cover ?? "")} playlist={displayPlaylist} size="card"/>
                </div>
                <div className="playlist-hero-info">
                    <span className="label">
                        {displayPlaylist.kind === "album"
                            ? "АЛЬБОМ · " + serviceName.toUpperCase()
                            : displayPlaylist.kind === "service"
                                ? "ПЛЕЙЛИСТ · " + serviceName.toUpperCase()
                                : kindLabels[displayPlaylist.kind]}
                    </span>
                    {displayPlaylist.name
                        ? <h1 className="library-title appear">{displayPlaylist.name}</h1>
                        : <Skeleton className="playlist-title-skeleton" width="60%" height={40} radius={10}/>}
                    {displayPlaylist.unavailable
                        ? <span className="mono">{displayPlaylist.subtitle}</span>
                        : isLoading && resolvedCount === 0
                            ? <Skeleton width={90} height={14} radius={6}/>
                            : meta.length > 0
                                ? <span className="mono">{meta.join(" · ")}</span>
                                : null}
                    <div className="playlist-actions">
                        {displayPlaylist.unavailable ? (
                            <button className="button accent" onClick={onOpenSources}>Подключить {displayPlaylist.unavailable}</button>
                        ) : (
                            <button className="button accent" disabled={playable.length === 0} onClick={() => onPlay(playable[0], playable)}>
                                <PlayIcon width={18} height={18}/>
                                Слушать
                            </button>
                        )}
                        {displayPlaylist.kind === "album" && (
                            <button
                                type="button"
                                className={albumSaved ? "button accent small" : "button outline-light small"}
                                aria-pressed={albumSaved}
                                disabled={isSavingAlbum}
                                onClick={handleToggleSaveAlbum}
                            >
                                {albumSaved ? (
                                    <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                                        <path d="M5 12.5l4.5 4.5L19 7.5"/>
                                    </svg>
                                ) : <PlusIcon width={18} height={18}/>}
                                {albumSaved ? "В медиатеке" : "В медиатеку"}
                            </button>
                        )}
                        {displayPlaylist.kind === "user" && (
                            <>
                                <button className="button outline-light small" onClick={onRename}>Переименовать</button>
                                <button className="button outline-light small" onClick={onDelete}>Удалить</button>
                            </>
                        )}
                        {displayPlaylist.externalUrl && (
                            <a className="button outline-light small" href={displayPlaylist.externalUrl} target="_blank" rel="noopener noreferrer">
                                {serviceName ? "Открыть в " + serviceName.replace(/Музыка$/, "Музыке") : "Открыть в сервисе"}
                            </a>
                        )}
                    </div>
                </div>
            </div>

            <SkeletonSwap isLoading={isLoading} skeleton={<TrackListSkeleton count={Math.min(Math.max(playlist.tracksCount || 6, 3), 8)}/>}>
            {tracks.length > 0 && (
                <ol
                    ref={listRef}
                    className="track-list appear"
                    style={paddingTop > 0 || paddingBottom > 0 ? { paddingTop, paddingBottom } : undefined}
                >
                    {visibleTracks.map((track, index) => (
                        <TrackRow
                            key={track.id}
                            track={track}
                            number={start + index + 1}
                            isPlaying={track.id === currentTrackId}
                            services={services}
                            onPlay={handleRowPlay}
                            onUnavailableClick={onOpenSources}
                            onRemove={handleRemove}
                        />
                    ))}
                </ol>
            )}
            </SkeletonSwap>
            {error && <p className="auth-error">{error}</p>}

            {!isLoading && !error && !playlist.unavailable && tracks.length === 0 && (
                <div className="library-empty">
                    <p>
                        {playlist.kind === "liked" && "Ставьте сердечко трекам — они будут собираться здесь. Лайки из подключённых сервисов тоже появятся тут."}
                        {playlist.kind === "user" && "Плейлист пуст. Нажмите «+» у любого трека в поиске, рекомендациях или медиатеке, чтобы добавить его сюда."}
                        {(playlist.kind === "service" || playlist.kind === "album") && "В этом списке нет треков, которые можно показать."}
                    </p>
                </div>
            )}

        </section>
    )
}

export default PlaylistView
