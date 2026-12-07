import type { AlbumRead, ServiceId } from "./music/types.ts";
import { fetchMyAlbums, removeAlbumFromLibrary, saveAlbumToLibrary } from "./api.ts";
import { createSyncedStore, useSyncedStore } from "./syncedStore.ts";

const store = createSyncedStore<AlbumRead[]>(() => []);

export function useSavedAlbums() {
    return useSyncedStore(store);
}

export function getSavedAlbums() {
    return store.get();
}

export function isAlbumSaved(albums: AlbumRead[], service?: ServiceId, serviceId?: string) {
    if (!service || !serviceId) {
        return false;
    }
    return albums.some((item) => item.service === service && item.service_id === serviceId);
}

export function clearSavedAlbumsCache() {
    store.clear();
}

export function syncSavedAlbums() {
    return store.sync(fetchMyAlbums);
}

export async function addSavedAlbum(album: {
    service: ServiceId
    service_id: string
    title?: string
    subtitle?: string
    artist?: string | null
    year?: number | null
    cover?: string | null
    tracks_count?: number | null
    external_url?: string | null
}): Promise<AlbumRead> {
    const saved = await saveAlbumToLibrary(album.service, album.service_id, {
        title: album.title,
        subtitle: album.subtitle,
        artist: album.artist,
        year: album.year,
        cover: album.cover,
        tracks_count: album.tracks_count,
        external_url: album.external_url,
    });
    const filtered = store.get().filter(
        (item) => !(item.service === saved.service && item.service_id === saved.service_id),
    );
    store.set([saved, ...filtered]);
    return saved;
}

export async function removeSavedAlbum(service: ServiceId, serviceId: string): Promise<void> {
    await removeAlbumFromLibrary(service, serviceId);
    store.set(
        store.get().filter((item) => !(item.service === service && item.service_id === serviceId)),
    );
}
