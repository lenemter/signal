import type { AlbumRead, ArtistRead, MusicSearchResponse, PlaylistSearchResult, ServiceError, ServiceId } from "./music/types.ts";
import type { SearchFilter } from "./route.ts";
import type { Track } from "./types.ts";

export type CachedSearch = {
    tracks: Track[]
    albums: AlbumRead[]
    artists: ArtistRead[]
    playlists: PlaylistSearchResult[]
    errors: ServiceError[]
    offsets: Record<SearchFilter, number>
    hasMore: Record<SearchFilter, boolean>
    timestamp: number
}

const CACHE_TTL_MS = 5 * 60 * 1000;
const MAX_CACHE_ENTRIES = 30;
const searchCache = new Map<string, CachedSearch>();
export const inFlightSearchRequests = new Map<string, Promise<MusicSearchResponse>>();

export function getSearchCacheKey(query: string, hasConnected: boolean, searchServices: ServiceId[]) {
    const svcPart = hasConnected ? [...searchServices].sort().join(",") : "default";
    return `${query.trim().toLowerCase()}|${svcPart}`;
}

export function getFreshSearchCache(key: string): CachedSearch | null {
    const entry = searchCache.get(key);
    if (!entry) {
        return null;
    }
    if (Date.now() - entry.timestamp > CACHE_TTL_MS) {
        searchCache.delete(key);
        return null;
    }
    return entry;
}

export function setSearchCache(key: string, entry: CachedSearch) {
    if (searchCache.size >= MAX_CACHE_ENTRIES && !searchCache.has(key)) {
        const oldestKey = searchCache.keys().next().value;
        if (oldestKey !== undefined) {
            searchCache.delete(oldestKey);
        }
    }
    searchCache.set(key, entry);
}

export function clearSearchCache() {
    searchCache.clear();
    inFlightSearchRequests.clear();
}
