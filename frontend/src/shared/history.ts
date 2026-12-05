import {
    deleteTrackFromHistory,
    fetchListeningHistory,
    fetchPlaylistPlays,
    loadUser,
    recordPlaylistPlay,
    recordTrackPlay,
} from "./api.ts";
import { trackFromRead } from "./music/convert.ts";
import { createSyncedStore, useSyncedStore } from "./syncedStore.ts";
import { getTrackKey, snapshotTrack, toTrackRef } from "./track.ts";
import type { Track } from "./types.ts";

const MAX_HISTORY = 100;

const tracksStore = createSyncedStore<Track[]>(() => []);
const playsStore = createSyncedStore<Record<string, number>>(() => ({}));

let pendingTracks: Track[] = [];
let pendingPlays: Record<string, number> = {};

function mergeTracks(head: Track[], tail: Track[]): Track[] {
    const seen = new Set(head.map(getTrackKey));
    const merged = [...head];
    for (const track of tail) {
        const key = getTrackKey(track);
        if (!seen.has(key)) {
            seen.add(key);
            merged.push(track);
        }
    }
    return merged.slice(0, MAX_HISTORY);
}

export function subscribeHistory(listener: () => void) {
    const stopTracks = tracksStore.subscribe(listener);
    const stopPlays = playsStore.subscribe(listener);
    return () => {
        stopTracks();
        stopPlays();
    };
}

export function syncHistory(): Promise<void> {
    return Promise.all([
        tracksStore.sync(async () => {
            pendingTracks = [];
            const items = await fetchListeningHistory();
            const fetched = items.map((item) => snapshotTrack(trackFromRead(item)));
            return pendingTracks.length > 0 ? mergeTracks(pendingTracks, fetched) : fetched;
        }),
        playsStore.sync(async () => {
            pendingPlays = {};
            const items = await fetchPlaylistPlays();
            const map: Record<string, number> = {};
            for (const item of items) {
                const time = Date.parse(item.played_at);
                map[item.playlist_id] = Number.isNaN(time) ? Date.now() : time;
            }
            return { ...map, ...pendingPlays };
        }),
    ]).then(() => undefined);
}

export function clearHistoryCache() {
    pendingTracks = [];
    pendingPlays = {};
    tracksStore.clear();
    playsStore.clear();
}

export const getHistory = tracksStore.get;

export function useHistoryTracks() {
    return useSyncedStore(tracksStore);
}

export function addToHistory(track: Track) {
    if (!loadUser()) {
        return;
    }
    const ref = toTrackRef(track);
    if (!ref) {
        return;
    }
    const entry = snapshotTrack(track);
    const key = getTrackKey(entry);
    pendingTracks = [entry, ...pendingTracks.filter((item) => getTrackKey(item) !== key)].slice(0, MAX_HISTORY);
    tracksStore.set(mergeTracks([entry], tracksStore.get()));

    recordTrackPlay(ref).catch(() => undefined);
}

export async function removeFromHistory(track: Track): Promise<void> {
    const key = getTrackKey(track);
    pendingTracks = pendingTracks.filter((item) => getTrackKey(item) !== key);
    tracksStore.set(tracksStore.get().filter((item) => getTrackKey(item) !== key));
    if (!loadUser() || !track.service || !track.serviceId) {
        return;
    }
    await deleteTrackFromHistory(track.service, track.serviceId);
}

export const getPlaylistPlays = playsStore.get;

export function usePlaylistPlays() {
    return useSyncedStore(playsStore);
}

export function markPlaylistPlayed(playlistId: string) {
    if (!loadUser()) {
        return;
    }
    const playedAt = Date.now();
    pendingPlays[playlistId] = playedAt;
    playsStore.set({ ...playsStore.get(), [playlistId]: playedAt });

    recordPlaylistPlay(playlistId).catch(() => undefined);
}
