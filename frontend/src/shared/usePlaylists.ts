import { useCallback, useEffect, useMemo, useState } from "react";
import { fetchDailyWave, fetchMyPlaylists, hideServicePlaylist, unhideServicePlaylist } from "./api.ts";
import { showToast } from "./toast.ts";
import { syncLikes } from "./likesSync.ts";
import { clearLikedCache, getTrackKey, selectLikedTracks, useLikesState } from "./favorites.ts";
import { clearUserPlaylistsCache, syncUserPlaylists, useUserPlaylists } from "./playlists.ts";
import { clearHistoryCache, syncHistory, useHistoryTracks, usePlaylistPlays } from "./history.ts";
import {
    clearSavedAlbumsCache,
    syncSavedAlbums,
    useSavedAlbums,
} from "./savedAlbums.ts";
import { clearTrimsCache, syncTrims } from "./player/trims.ts";
import { seededShuffle } from "./waveStream.ts";
import { trackFromFile, trackFromRead } from "./music/convert.ts";
import { getServiceName } from "./music/services.ts";
import { coverUrl } from "./coverTemplates.ts";
import { plural, trackCount } from "./format.ts";
import type { PlaylistRead, ServiceError, ServiceId, WaveResponse } from "./music/types.ts";
import type { Service, Track, User, UserFile } from "./types.ts";

export const LIKED_PLAYLIST_ID = "liked";

type LibraryPlaylistBase = {
    id: string
    name: string
    subtitle: string
    tracks: Track[] | null
    tracksCount: number
    duration: number
    cover?: string
    covers: string[]
    externalUrl?: string
    unavailable?: string
    hidden?: boolean
}

export type LibraryPlaylist = LibraryPlaylistBase & (
    | { kind: "liked" }
    | { kind: "user"; playlistId: string }
    | { kind: "service"; service: ServiceId; serviceId: string }
    | { kind: "album"; service: ServiceId; serviceId: string }
)

function resolveTracks(tracks: Track[], files: UserFile[], offline: string[], likedKeys: Set<string>) {
    const result: Track[] = [];
    for (const track of tracks) {
        if (track.service === "local") {
            const file = files.find((item) => String(item.id) === track.serviceId);
            if (file) {
                result.push(trackFromFile(file));
            }
        } else {
            const isOffline = track.service !== undefined && offline.includes(track.service);
            result.push({
                ...track,
                liked: likedKeys.has(getTrackKey(track)),
                unavailable: isOffline && track.service ? getServiceName(track.service) : undefined,
            });
        }
    }
    return result;
}

function getCovers(tracks: Track[]) {
    const covers: string[] = [];
    for (const track of tracks) {
        if (track.cover && !covers.includes(track.cover)) {
            covers.push(track.cover);
        }
        if (covers.length === 4) {
            break;
        }
    }
    return covers;
}

function describeTracks(tracks: Track[]) {
    const sources = new Set(tracks.map((track) => track.service ?? track.source));
    const text = trackCount(tracks.length);
    if (sources.size > 1) {
        return text + " из " + sources.size + " " + plural(sources.size, "сервиса", "сервисов", "сервисов");
    }
    return text;
}

function sumDuration(tracks: Track[]) {
    return tracks.reduce((total, track) => total + (track.duration || 0), 0);
}

export function usePlaylists(user: User | null, services: Service[], files: UserFile[], servicesReady: boolean) {
    const email = user?.email;
    const likesState = useLikesState();
    const userPlaylists = useUserPlaylists();
    const savedAlbums = useSavedAlbums();
    const historyTracks = useHistoryTracks();
    const playlistPlays = usePlaylistPlays();
    const [servicePlaylists, setServicePlaylists] = useState<PlaylistRead[]>([]);
    const [serviceErrors, setServiceErrors] = useState<ServiceError[]>([]);
    const [isLoading, setIsLoading] = useState(false);
    const [remoteWaveState, setRemoteWaveState] = useState<{ email: string, data: WaveResponse } | null>(null);
    const remoteWave = email && remoteWaveState?.email === email ? remoteWaveState.data : null;
    const online = services.filter((service) => service.online).map((service) => service.id);
    const onlineKey = online.join(",");
    const offline = useMemo(
        () => (servicesReady ? services.filter((service) => !service.online).map((service) => service.id as string) : []),
        [services, servicesReady],
    );

    useEffect(() => {
        if (email) {
            syncLikes();
        } else {
            clearLikedCache();
        }
    }, [email, onlineKey]);

    useEffect(() => {
        if (email) {
            syncUserPlaylists();
        } else {
            clearUserPlaylistsCache();
        }
    }, [email]);

    useEffect(() => {
        if (email) {
            syncSavedAlbums();
        } else {
            clearSavedAlbumsCache();
        }
    }, [email, onlineKey]);

    useEffect(() => {
        if (email) {
            syncHistory();
        } else {
            clearHistoryCache();
        }
    }, [email]);

    useEffect(() => {
        if (email) {
            syncTrims();
        } else {
            clearTrimsCache();
        }
    }, [email]);

    useEffect(() => {
        if (!email || !servicesReady) {
            return;
        }
        let isCancelled = false;
        fetchDailyWave(30, false)
            .then((data) => {
                if (!isCancelled) {
                    setRemoteWaveState({ email, data });
                }
            })
            .catch(() => {});
        return () => {
            isCancelled = true;
        };
    }, [email, servicesReady, onlineKey]);

    const refreshWave = useCallback(async (forceRefresh = true) => {
        if (!email) {
            return;
        }
        try {
            const data = await fetchDailyWave(30, forceRefresh);
            setRemoteWaveState({ email, data });
        } catch {
            // Keep existing wave if refresh fails
        }
    }, [email]);

    useEffect(() => {
        if (!email || onlineKey === "") {
            return;
        }

        let isCancelled = false;
        Promise.resolve().then(() => {
            if (!isCancelled) {
                setIsLoading(true);
            }
        });

        Promise.allSettled([fetchMyPlaylists()]).then(([playlistsResult]) => {
            if (isCancelled) {
                return;
            }
            if (playlistsResult.status === "fulfilled") {
                const { items, errors } = playlistsResult.value;
                setServicePlaylists(items.map((item) => ({ ...item, tracks: null })));
                const nextErrors = errors ?? [];
                setServiceErrors(nextErrors);
                if (nextErrors.length > 0) {
                    showToast(nextErrors.map((err) => err.message).join(" • "));
                }
            } else {
                setServicePlaylists([]);
                setServiceErrors([]);
            }
            setIsLoading(false);
        });

        return () => {
            isCancelled = true;
        };
    }, [email, onlineKey]);

    const activeServicePlaylists = useMemo(
        () => (email && onlineKey !== "" ? servicePlaylists : []),
        [email, onlineKey, servicePlaylists],
    );
    const activeServiceErrors = email && onlineKey !== "" ? serviceErrors : [];
    const activeIsLoading = Boolean(email && onlineKey !== "" && isLoading);

    const likedTracks = useMemo(() => selectLikedTracks(likesState), [likesState]);
    const likedKeys = useMemo(() => new Set(likedTracks.map(getTrackKey)), [likedTracks]);

    const playlists = useMemo(() => {
        const result: LibraryPlaylist[] = [];

        const liked = resolveTracks(likedTracks, files, offline, likedKeys).map((track) => ({ ...track, liked: true }));
        result.push({
            id: LIKED_PLAYLIST_ID,
            kind: "liked",
            name: "Понравившиеся",
            subtitle: liked.length > 0 ? "Собирается сам · " + describeTracks(liked) : "Собирается сам из ваших лайков",
            tracks: liked,
            tracksCount: liked.length,
            duration: sumDuration(liked),
            covers: getCovers(liked),
        });

        for (const playlist of userPlaylists) {
            const tracks = resolveTracks(playlist.tracks, files, offline, likedKeys);
            result.push({
                id: "user:" + playlist.id,
                kind: "user",
                playlistId: playlist.id,
                name: playlist.name,
                subtitle: tracks.length > 0 ? "Ваш плейлист " + describeTracks(tracks) : "Ваш плейлист пока пустой",
                tracks: tracks,
                tracksCount: tracks.length,
                duration: sumDuration(tracks),
                covers: getCovers(tracks),
            });
        }

        for (const playlist of activeServicePlaylists) {
            const serviceName = getServiceName(playlist.service);
            const isOnline = !offline.includes(playlist.service);
            const count = playlist.tracks_count ?? 0;
            result.push({
                id: "service:" + playlist.service + ":" + playlist.service_id,
                kind: "service",
                name: playlist.name,
                subtitle: isOnline
                    ? serviceName + (count > 0 ? " · " + trackCount(count) : "")
                    : "Недоступно · подключите сервис " + serviceName,
                tracks: null,
                tracksCount: count,
                duration: 0,
                cover: coverUrl(playlist.cover) ?? playlist.artwork_url ?? undefined,
                covers: [],
                service: playlist.service,
                serviceId: playlist.service_id,
                externalUrl: playlist.external_url ?? undefined,
                unavailable: isOnline ? undefined : serviceName,
                hidden: Boolean(playlist.hidden),
            });
        }

        for (const album of savedAlbums) {
            const serviceName = getServiceName(album.service);
            const count = album.tracks_count ?? 0;
            const subtitleParts = [album.artist || "Альбом", serviceName, count > 0 ? trackCount(count) : null];
            result.push({
                id: "album:" + album.service + ":" + album.service_id,
                kind: "album",
                name: album.title,
                subtitle: subtitleParts.filter(Boolean).join(" · "),
                tracks: null,
                tracksCount: count,
                duration: 0,
                cover: coverUrl(album.cover) ?? album.artwork_url ?? undefined,
                covers: [],
                service: album.service,
                serviceId: album.service_id,
                externalUrl: album.external_url ?? undefined,
            });
        }

        return result;
    }, [likedTracks, likedKeys, userPlaylists, savedAlbums, files, activeServicePlaylists, offline]);

    const recentTracks = useMemo(() => {
        return resolveTracks(historyTracks, files, offline, likedKeys).slice(0, RECENT_COUNT);
    }, [historyTracks, files, offline, likedKeys]);

    const continuePlaylists = useMemo(() => {
        return [...playlists]
            .filter((playlist) => !playlist.hidden)
            .filter((playlist) => playlist.kind !== "liked" || playlist.tracksCount > 0 || playlistPlays[playlist.id])
            .sort((a, b) => (playlistPlays[b.id] ?? 0) - (playlistPlays[a.id] ?? 0))
            .slice(0, CONTINUE_COUNT);
    }, [playlists, playlistPlays]);

    const localWave = useMemo(() => buildWave(playlists, recentTracks, historyTracks), [playlists, recentTracks, historyTracks]);

    const wave = useMemo<DailyWave>(() => {
        if (!remoteWave || remoteWave.tracks.length === 0) {
            return localWave;
        }
        const resolved = resolveTracks(
            remoteWave.tracks.map(trackFromRead),
            files,
            offline,
            likedKeys,
        );
        if (resolved.length === 0) {
            return localWave;
        }
        return {
            seed: remoteWave.seed,
            date: localWave.date,
            title: localWave.title,
            description: describeWave(resolved, historyTracks),
            tracks: resolved,
            duration: sumDuration(resolved),
        };
    }, [remoteWave, localWave, files, offline, likedKeys, historyTracks]);

    const togglePlaylistHidden = useCallback(async (service: ServiceId, serviceId: string, hidden: boolean) => {
        const update = (value: boolean) => {
            setServicePlaylists((prev) =>
                prev.map((item) =>
                    item.service === service && item.service_id === serviceId
                        ? { ...item, hidden: value }
                        : item,
                ),
            );
        };
        update(hidden);
        try {
            if (hidden) {
                await hideServicePlaylist(service, serviceId);
            } else {
                await unhideServicePlaylist(service, serviceId);
            }
        } catch (err) {
            update(!hidden);
            throw err;
        }
    }, []);

    return {
        playlists,
        serviceErrors: activeServiceErrors,
        isLoading: activeIsLoading,
        recentTracks,
        continuePlaylists,
        wave,
        refreshWave,
        togglePlaylistHidden,
    };
}

const RECENT_COUNT = 10;
const CONTINUE_COUNT = 5;

export type DailyWave = {
    seed: string
    date: string
    title: string
    description: string
    tracks: Track[]
    duration: number
}

function getWaveTitle(hour: number) {
    if (hour >= 5 && hour < 12) {
        return "Утренний эфир";
    }
    if (hour >= 12 && hour < 17) {
        return "Дневной эфир";
    }
    if (hour >= 17 && hour < 22) {
        return "Эфир на закате";
    }
    return "Ночной эфир";
}

function joinNames(names: string[]) {
    if (names.length <= 1) {
        return names[0] ?? "";
    }
    return names.slice(0, -1).join(", ") + " и " + names[names.length - 1];
}

function describeWave(tracks: Track[], history: Track[]) {
    if (tracks.length === 0) {
        return "Поставьте лайки, соберите плейлист или загрузите свою музыку — волна дня соберётся из них.";
    }
    const historyKeys = new Set(history.map(getTrackKey));
    const names = [...new Set(tracks.map((track) => getServiceName(track.service ?? track.source)))];
    const fromHistory = tracks.filter((track) => historyKeys.has(getTrackKey(track))).length;
    return "Персональная волна из ваших лайков, плейлистов"
        + (fromHistory > 0 ? " и недавних прослушиваний" : "")
        + (names.length > 0 ? ". Источники: " + joinNames(names) : "")
        + ". Один поток — без переключения приложений.";
}

function buildWave(playlists: LibraryPlaylist[], recent: Track[], history: Track[]): DailyWave {
    const now = new Date();
    const day = String(now.getDate()).padStart(2, "0") + "." + String(now.getMonth() + 1).padStart(2, "0");
    const pool = new Map<string, Track>();
    const add = (track: Track) => {
        if (track.service && !track.unavailable && !pool.has(getTrackKey(track))) {
            pool.set(getTrackKey(track), track);
        }
    };

    playlists.forEach((playlist) => playlist.tracks?.forEach(add));
    recent.forEach(add);
    const seed = day + "." + now.getFullYear();
    const tracks = seededShuffle([...pool.values()], seed);
    const duration = sumDuration(tracks);
    const description = describeWave(tracks, history);

    return { seed, date: day, title: getWaveTitle(now.getHours()), description, tracks, duration };
}
