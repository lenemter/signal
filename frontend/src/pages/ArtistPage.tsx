import { useEffect, useMemo, useRef, useState } from "react";
import Header from "../widgets/Header.tsx";
import PlaylistView from "../widgets/PlaylistView.tsx";
import TrackRow from "../entities/TrackRow.tsx";
import PlaylistCover from "../entities/PlaylistCover.tsx";
import { PlaylistCardSkeleton, Skeleton, TrackListSkeleton } from "../entities/Skeleton.tsx";
import { fetchArtistProfile, fetchArtistRadio, fetchArtistTracks } from "../shared/api.ts";
import { getTrackIdentity } from "../shared/track.ts";
import { useAppContext } from "../shared/AppContext.tsx";
import {
    deleteInflightArtistRequest,
    getArtistCacheKey,
    getFreshArtistCache,
    getInflightArtistRequest,
    setArtistCache,
    setInflightArtistRequest,
} from "../shared/artistCache.ts";
import { coverUrl, fallbackCover } from "../shared/coverTemplates.ts";
import { trackFromRead } from "../shared/music/convert.ts";
import { getServiceName } from "../shared/music/services.ts";
import { showToast } from "../shared/toast.ts";
import { createWaveStream } from "../shared/waveStream.ts";
import type { Track } from "../shared/types.ts";
import type { ArtistAlbumRead, ArtistProfileRead, ServiceId } from "../shared/music/types.ts";
import type { ArtistRef, SearchCollectionRef } from "../shared/route.ts";
import type { LibraryPlaylist } from "../shared/usePlaylists.ts";
import PlayIcon from "../shared/icons/play.svg?react";
import SkeletonSwap from "../entities/SkeletonSwap.tsx";

type ArtistPageProps = {
    artist: ArtistRef
    selectedCollectionRef?: SearchCollectionRef | null
    onSelectCollection: (collection: SearchCollectionRef | null) => void
    onBack: () => void
}

const SERVICE_CODES: Record<string, string> = {
    yandex: "ЯМ",
    youtube: "YT",
    vk: "VK",
    spotify: "SP",
    soundcloud: "SC",
    local: "ФАЙЛ",
};

function albumToLibraryPlaylist(album: ArtistAlbumRead): LibraryPlaylist {
    const subtitleParts = [album.subtitle || album.artist || "Альбом", getServiceName(album.service)];
    const cover = coverUrl(album.artwork_url || album.cover);
    return {
        id: `album:${album.service}:${album.service_id}`,
        kind: "album",
        service: album.service,
        serviceId: album.service_id,
        name: album.title,
        subtitle: subtitleParts.filter(Boolean).join(" · "),
        cover,
        covers: cover ? [cover] : [],
        tracks: null,
        tracksCount: album.tracks_count ?? 0,
        duration: 0,
        externalUrl: album.external_url ?? undefined,
    };
}

function ArtistPage({ artist, selectedCollectionRef = null, onSelectCollection, onBack }: ArtistPageProps) {
    const {
        user,
        services,
        servicesReady,
        searchServices,
        currentTrack,
        onPlayTrack,
        onLogout,
        onSearch,
        onServicesChange,
        onOpenSources,
        onOpenArtist,
    } = useAppContext();

    const hasConnected = services.some((service) => service.online);
    const activeServices = useMemo<ServiceId[]>(() => {
        if (hasConnected && searchServices.length > 0) {
            return searchServices;
        }
        return services.filter((s) => s.online).map((s) => s.id);
    }, [hasConnected, searchServices, services]);

    const cacheKey = getArtistCacheKey({
        service: artist.service,
        serviceId: artist.serviceId,
        name: artist.name,
        services: activeServices,
    });
    const initialCached = servicesReady ? getFreshArtistCache(cacheKey) : null;

    const [profile, setProfile] = useState<ArtistProfileRead | null>(initialCached);
    const [isLoading, setIsLoading] = useState(initialCached === null);
    const [error, setError] = useState("");
    const [isStartingRadio, setIsStartingRadio] = useState(false);
    const [allTracksState, setAllTracksState] = useState<{ key: string, tracks: Track[] } | null>(null);
    const [isLoadingAll, setIsLoadingAll] = useState(false);
    const radioPrefetchingRef = useRef(false);

    useEffect(() => {
        if (!servicesReady || getFreshArtistCache(cacheKey) !== null) {
            return;
        }
        let isActual = true;

        let request = getInflightArtistRequest(cacheKey);
        if (!request) {
            request = fetchArtistProfile({
                service: artist.service,
                serviceId: artist.serviceId,
                name: artist.name,
                services: activeServices,
            }).finally(() => {
                deleteInflightArtistRequest(cacheKey);
            });
            setInflightArtistRequest(cacheKey, request);
        }

        request
            .then((data) => {
                if (!isActual) {
                    return;
                }
                setArtistCache(cacheKey, data);
                setProfile(data);
                setIsLoading(false);
            })
            .catch((err) => {
                if (!isActual) {
                    return;
                }
                setError(err instanceof Error ? err.message : "Не удалось загрузить страницу исполнителя");
                setIsLoading(false);
            });

        return () => {
            isActual = false;
        };
    }, [cacheKey, servicesReady, artist.service, artist.serviceId, artist.name, activeServices]);

    const selectedCollection = useMemo<LibraryPlaylist | null>(() => {
        if (!selectedCollectionRef) {
            return null;
        }
        const found = profile?.albums.find(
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
            name: artist.name || "Альбом",
            subtitle: getServiceName(selectedCollectionRef.service),
            covers: [],
            tracks: null,
            tracksCount: 0,
            duration: 0,
        };
    }, [selectedCollectionRef, profile, artist.name]);

    const topTracks = useMemo(
        () => (profile?.top_tracks ?? []).map(trackFromRead),
        [profile],
    );

    const profileKey = profile ? profile.service + ":" + profile.service_id : "";
    const allTracks = allTracksState?.key === profileKey ? allTracksState.tracks : null;
    const shownTracks = allTracks ?? topTracks;

    async function handleShowAll() {
        if (!profile || isLoadingAll) {
            return;
        }
        if (allTracks) {
            setAllTracksState(null);
            return;
        }
        setIsLoadingAll(true);
        const key = profileKey;
        try {
            const res = await fetchArtistTracks({
                name: profile.name,
                sources: profile.sources.map((s) => ({ service: s.service, serviceId: s.service_id })),
                services: activeServices,
            });
            const seen = new Set<string>();
            const merged = [...topTracks, ...res.tracks.map(trackFromRead)].filter((track) => {
                const identity = getTrackIdentity(track);
                if (seen.has(identity)) {
                    return false;
                }
                seen.add(identity);
                return true;
            });
            if (merged.length <= topTracks.length) {
                showToast("Других треков исполнителя не нашлось");
                return;
            }
            setAllTracksState({ key, tracks: merged });
        } catch {
            showToast("Не удалось загрузить все треки исполнителя");
        } finally {
            setIsLoadingAll(false);
        }
    }

    async function handleStartRadio() {
        if (!profile || isStartingRadio) {
            return;
        }
        setIsStartingRadio(true);
        const sourcesParam = profile.sources.map((s) => ({ service: s.service, serviceId: s.service_id }));
        const seedTracksParam: { service: ServiceId, serviceId: string }[] = [];
        for (const t of profile.top_tracks) {
            if (!seedTracksParam.some((item) => item.service === t.service)) {
                seedTracksParam.push({ service: t.service, serviceId: t.service_id });
            }
        }
        try {
            const res = await fetchArtistRadio({
                name: profile.name,
                sources: sourcesParam,
                seedTracks: seedTracksParam,
                services: activeServices,
                limit: 20,
            });
            const initialTracks = res.tracks.map(trackFromRead);
            if (initialTracks.length === 0) {
                showToast("Не удалось подобрать треки для радио");
                return;
            }
            const stream = createWaveStream(initialTracks, `artist-radio:${profile.name}:${Date.now()}`, [], {
                onLowBuffer: (seenKeys) => {
                    if (radioPrefetchingRef.current) {
                        return;
                    }
                    radioPrefetchingRef.current = true;
                    fetchArtistRadio({
                        name: profile.name,
                        sources: sourcesParam,
                        seedTracks: seedTracksParam,
                        services: activeServices,
                        exclude: seenKeys.slice(-40),
                        limit: 15,
                    })
                        .then((nextRes) => {
                            const nextTracks: Track[] = nextRes.tracks.map(trackFromRead);
                            if (nextTracks.length > 0) {
                                stream.appendTracks(nextTracks);
                            }
                        })
                        .catch(() => {})
                        .finally(() => {
                            radioPrefetchingRef.current = false;
                        });
                },
            });
            const first = stream.take(Math.min(5, initialTracks.length));
            if (first.length > 0) {
                onPlayTrack(first[0], first, stream.canRepeat ? stream.take : undefined);
            }
        } catch (err) {
            showToast(err instanceof Error ? err.message : "Не удалось запустить радио по исполнителю");
        } finally {
            setIsStartingRadio(false);
        }
    }

    if (selectedCollection) {
        return (
            <main className="main">
                <Header user={user} services={services} onLogout={onLogout} onSearch={onSearch} onServicesChange={onServicesChange}/>
                <PlaylistView
                    key={selectedCollection.id}
                    playlist={selectedCollection}
                    services={services}
                    currentTrackId={currentTrack.id}
                    backLabel="← ИСПОЛНИТЕЛЬ"
                    onPlay={onPlayTrack}
                    onBack={() => onSelectCollection(null)}
                    onRename={() => {}}
                    onDelete={() => {}}
                    onOpenSources={onOpenSources}
                />
            </main>
        );
    }

    const displayName = profile?.name || artist.name || "Исполнитель";
    const avatarUrl = coverUrl(profile?.artwork_url || profile?.cover) || (profile ? fallbackCover(profile.service_id) : "");

    return (
        <main className="main">
            <Header user={user} services={services} onLogout={onLogout} onSearch={onSearch} onServicesChange={onServicesChange}/>

            <section className="section artist-page">
                <button type="button" className="link-plain section-link playlist-back" onClick={onBack}>
                    ← НАЗАД
                </button>

                <SkeletonSwap isLoading={isLoading} skeleton={(
                    <>
                        <div className="artist-hero" aria-busy="true" aria-label="Загружаем исполнителя">
                            <div className="artist-avatar">
                                <Skeleton width="100%" height="100%" radius="50%"/>
                            </div>
                            <div className="artist-hero-meta">
                                <Skeleton width={96} height={12}/>
                                <Skeleton width="min(380px, 70%)" height={44} radius={12}/>
                                <Skeleton width={120} height={14}/>
                                <div className="artist-actions">
                                    <Skeleton width={214} height={48} radius={26}/>
                                    <Skeleton width={100} height={48} radius={26}/>
                                    <Skeleton width={36} height={24} radius={6}/>
                                    <Skeleton width={36} height={24} radius={6}/>
                                </div>
                            </div>
                        </div>
                        <div className="search-group">
                            <div className="section-header">
                                <Skeleton width={260} height={30} radius={10}/>
                            </div>
                            <TrackListSkeleton count={5}/>
                        </div>
                        <div className="search-group">
                            <div className="section-header">
                                <Skeleton width={230} height={30} radius={10}/>
                            </div>
                            <div className="playlist-grid">
                                {[0, 1, 2, 3].map((idx) => (
                                    <PlaylistCardSkeleton key={idx} index={idx}/>
                                ))}
                            </div>
                        </div>
                    </>
                )}>
                {error ? (
                    <div className="artist-empty">
                        <p className="search-note error">{error}</p>
                        <button type="button" className="button outline-light small" onClick={onBack}>
                            Вернуться назад
                        </button>
                    </div>
                ) : profile && (
                    <>
                        <div className="artist-hero appear">
                            <div className="artist-avatar">
                                {avatarUrl ? (
                                    <img src={avatarUrl} alt={displayName}/>
                                ) : (
                                    <span className="artist-avatar-fallback">{displayName[0]?.toUpperCase() ?? "?"}</span>
                                )}
                            </div>
                            <div className="artist-hero-meta">
                                <span className="mono artist-eyebrow">ИСПОЛНИТЕЛЬ</span>
                                <h1 className="artist-title">{displayName}</h1>

                                {profile.genres.length > 0 && (
                                    <p className="artist-stats">
                                        <span>{profile.genres.slice(0, 5).join(", ")}</span>
                                    </p>
                                )}

                                <div className="artist-actions">
                                    {topTracks.length > 0 && (
                                        <button
                                            type="button"
                                            className="button accent"
                                            onClick={() => onPlayTrack(topTracks[0], topTracks)}
                                        >
                                            <PlayIcon width={16} height={16}/>
                                            <span>Слушать популярное</span>
                                        </button>
                                    )}
                                    <button
                                        type="button"
                                        className="button outline-light"
                                        disabled={isStartingRadio}
                                        onClick={handleStartRadio}
                                    >
                                        <span>{isStartingRadio ? "Запускаем радио…" : "Радио"}</span>
                                    </button>
                                    {profile.sources.length > 0 && (
                                        <div className="artist-sources">
                                            {profile.sources.map((src) => (
                                                src.external_url ? (
                                                    <a
                                                        key={src.service + ":" + src.service_id}
                                                        href={src.external_url}
                                                        target="_blank"
                                                        rel="noreferrer"
                                                        className="tag artist-source-link"
                                                        title={`Открыть в ${getServiceName(src.service)}`}
                                                    >
                                                        {SERVICE_CODES[src.service] ?? src.service.toUpperCase()}
                                                    </a>
                                                ) : (
                                                    <span key={src.service + ":" + src.service_id} className="tag">
                                                        {SERVICE_CODES[src.service] ?? src.service.toUpperCase()}
                                                    </span>
                                                )
                                            ))}
                                        </div>
                                    )}
                                </div>
                            </div>
                        </div>

                        {profile.errors.length > 0 && (
                            <p className="search-note">
                                Часть сервисов не ответила ({profile.errors.map((e) => getServiceName(e.service)).join(", ")}) — показаны доступные данные.
                            </p>
                        )}

                        {topTracks.length > 0 && (
                            <div className="search-group appear">
                                <div className="section-header">
                                    <h2>{allTracks ? "Все треки" : "Популярные треки"}</h2>
                                    <span className="mono">{shownTracks.length}</span>
                                    <button type="button" className="link-plain section-link" onClick={handleShowAll} disabled={isLoadingAll}>
                                        {isLoadingAll ? "ЗАГРУЖАЕМ…" : allTracks ? "ТОЛЬКО ПОПУЛЯРНЫЕ" : "ВСЕ ТРЕКИ →"}
                                    </button>
                                </div>
                                <ol className="track-list">
                                    {shownTracks.map((track, idx) => (
                                        <TrackRow
                                            key={track.id}
                                            track={track}
                                            number={idx + 1}
                                            isPlaying={track.id === currentTrack.id}
                                            services={services}
                                            onPlay={() => onPlayTrack(track, shownTracks)}
                                            onUnavailableClick={onOpenSources}
                                        />
                                    ))}
                                </ol>
                            </div>
                        )}

                        {profile.albums.length > 0 && (
                            <div className="search-group appear">
                                <div className="section-header">
                                    <h2>Альбомы и синглы</h2>
                                    <span className="mono">{profile.albums.length}</span>
                                </div>
                                <div className="playlist-grid">
                                    {profile.albums.map((album) => {
                                        const card = albumToLibraryPlaylist(album);
                                        return (
                                            <button
                                                key={card.id}
                                                type="button"
                                                className="playlist-card"
                                                onClick={() => onSelectCollection({
                                                    kind: "album",
                                                    service: album.service,
                                                    serviceId: album.service_id,
                                                })}
                                            >
                                                <PlaylistCover playlist={card} size="card"/>
                                                <span className="playlist-card-title">{album.title}</span>
                                                <span className="playlist-card-subtitle">
                                                    {[
                                                        album.year ? String(album.year) : null,
                                                        album.sources.map((s) => SERVICE_CODES[s.service] ?? s.service.toUpperCase()).join(" · "),
                                                    ].filter(Boolean).join(" · ")}
                                                </span>
                                            </button>
                                        );
                                    })}
                                </div>
                            </div>
                        )}

                        {profile.related_artists.length > 0 && (
                            <div className="search-group appear">
                                <div className="section-header">
                                    <h2>Похожие исполнители</h2>
                                    <span className="mono">{profile.related_artists.length}</span>
                                </div>
                                <div className="artist-grid">
                                    {profile.related_artists.map((rel) => {
                                        const relCover = coverUrl(rel.artwork_url || rel.cover);
                                        return (
                                            <button
                                                key={rel.service + ":" + rel.service_id}
                                                type="button"
                                                className="artist-card"
                                                onClick={() => onOpenArtist({
                                                    service: rel.service,
                                                    serviceId: rel.service_id,
                                                    name: rel.name,
                                                })}
                                            >
                                                <span className="artist-card-avatar">
                                                    {relCover ? (
                                                        <img src={relCover} alt="" loading="lazy"/>
                                                    ) : (
                                                        <span className="artist-avatar-fallback" aria-hidden="true">{rel.name[0]?.toUpperCase() ?? "?"}</span>
                                                    )}
                                                </span>
                                                <span className="artist-card-name">{rel.name}</span>
                                                <span className="playlist-card-subtitle search-card-meta artist-card-meta">
                                                    <span>Исполнитель</span>
                                                    <span className="tag" title={getServiceName(rel.service)}>{SERVICE_CODES[rel.service] ?? rel.service.toUpperCase()}</span>
                                                </span>
                                            </button>
                                        );
                                    })}
                                </div>
                            </div>
                        )}
                    </>
                )}
                </SkeletonSwap>
            </section>
        </main>
    );
}

export default ArtistPage
