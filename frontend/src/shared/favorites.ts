import type { Track } from "./types.ts";
import { likeTrack, unlikeTrack } from "./api.ts";
import { createSyncedStore, useHasSynced, useSyncedStore } from "./syncedStore.ts";
import { getTrackKey, persistableCover, snapshotTrack } from "./track.ts";

export { getTrackKey };

type LikedEntry = {
    key: string
    track: Track
    likedAt: number
}

type LikesState = {
    entries: LikedEntry[]
    hiddenKeys: Set<string>
    unlikedKeys?: Set<string>
}

const store = createSyncedStore<LikesState>(() => ({ entries: [], hiddenKeys: new Set(), unlikedKeys: new Set() }));

function getLikeKey(service: string, serviceId: string) {
    return service + ":" + serviceId;
}

function snapshot(track: Track): Track {
    return { ...snapshotTrack(track), liked: true };
}

export const subscribeLikes = store.subscribe;

export function useLikesState() {
    return useSyncedStore(store);
}

export function useLikesHasSynced() {
    return useHasSynced(store);
}

export function selectLikedTracks(state: LikesState): Track[] {
    const { entries, hiddenKeys } = state;
    return entries
        .filter((entry) => !hiddenKeys.has(entry.key))
        .sort((a, b) => b.likedAt - a.likedAt)
        .map((entry) => ({ ...entry.track, liked: true }));
}

export function getLikedTracks(): Track[] {
    return selectLikedTracks(store.get());
}

export function useIsTrackLiked(track: Track): boolean {
    const state = useLikesState();
    const key = getTrackKey(track);
    if (state.hiddenKeys.has(key) || state.unlikedKeys?.has(key)) {
        return false;
    }
    return state.entries.some((entry) => entry.key === key) || track.liked === true;
}

export function isTrackLiked(service: string, serviceId: string) {
    const key = getLikeKey(service, serviceId);
    const { entries, hiddenKeys } = store.get();
    return entries.some((entry) => entry.key === key) && !hiddenKeys.has(key);
}

export function isLikeHidden(service: string, serviceId: string) {
    return store.get().hiddenKeys.has(getLikeKey(service, serviceId));
}

function buildEntries(tracks: Track[]): LikedEntry[] {
    const now = Date.now();
    return tracks.map((track, index) => ({
        key: getTrackKey(track),
        track: snapshot(track),
        likedAt: now - index,
    }));
}

export function setLikedCache(tracks: Track[]) {
    store.set({ ...store.get(), entries: buildEntries(tracks) });
}

export function syncLikedCache(fetcher: () => Promise<Track[]>): Promise<void> {
    return store.sync(async () => {
        const tracks = await fetcher();
        return {
            ...store.get(),
            entries: buildEntries(tracks),
            unlikedKeys: new Set(),
        };
    });
}

export function clearLikedCache() {
    store.clear();
}

function likeInfo(track: Track) {
    return { title: track.title, artist: track.artist, cover: persistableCover(track.cover), duration: track.duration };
}

export async function sendLike(track: Track) {
    if (track.service && track.serviceId) {
        await likeTrack(track.service, track.serviceId, likeInfo(track));
    }
}

export async function setTrackLiked(track: Track, liked: boolean) {
    const key = getTrackKey(track);
    const before = store.get();

    const nextEntries = before.entries.filter((entry) => entry.key !== key);
    const nextHidden = new Set(before.hiddenKeys);
    const nextUnliked = new Set(before.unlikedKeys);
    if (liked) {
        nextEntries.push({ key, track: snapshot(track), likedAt: Date.now() });
        nextHidden.delete(key);
        nextUnliked.delete(key);
    } else {
        nextUnliked.add(key);
    }
    store.set({ entries: nextEntries, hiddenKeys: nextHidden, unlikedKeys: nextUnliked });

    if (!track.service || !track.serviceId) {
        return;
    }

    try {
        if (liked) {
            await sendLike(track);
        } else {
            await unlikeTrack(track.service, track.serviceId);
            if (track.service !== "local") {
                const current = store.get();
                const hidden = new Set(current.hiddenKeys);
                hidden.add(key);
                store.set({ ...current, hiddenKeys: hidden });
            }
        }
    } catch (err) {
        store.set(before);
        throw err;
    }
}
