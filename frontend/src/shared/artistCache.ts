import type { ArtistProfileRead, ServiceId } from "./music/types.ts";

type CachedArtist = {
    profile: ArtistProfileRead
    timestamp: number
}

const ARTIST_CACHE_TTL_MS = 15 * 60 * 1000;
const MAX_ARTIST_CACHE = 40;
const artistCache = new Map<string, CachedArtist>();
const inflightArtistRequests = new Map<string, Promise<ArtistProfileRead>>();

export function getArtistCacheKey(params: {
    service?: ServiceId
    serviceId?: string
    name?: string
    services?: ServiceId[]
}): string {
    const svcPart = params.services && params.services.length > 0
        ? [...params.services].sort().join(",")
        : "default";
    if (params.service && params.serviceId) {
        return `${params.service}:${params.serviceId}|${svcPart}`;
    }
    return `name:${(params.name ?? "").trim().toLowerCase()}|${svcPart}`;
}

export function getFreshArtistCache(key: string): ArtistProfileRead | null {
    const entry = artistCache.get(key);
    if (!entry) {
        return null;
    }
    if (Date.now() - entry.timestamp > ARTIST_CACHE_TTL_MS) {
        artistCache.delete(key);
        return null;
    }
    return entry.profile;
}

export function setArtistCache(key: string, profile: ArtistProfileRead) {
    if (artistCache.size >= MAX_ARTIST_CACHE && !artistCache.has(key)) {
        const oldestKey = artistCache.keys().next().value;
        if (oldestKey !== undefined) {
            artistCache.delete(oldestKey);
        }
    }
    artistCache.set(key, { profile, timestamp: Date.now() });
}

export function getInflightArtistRequest(key: string) {
    return inflightArtistRequests.get(key);
}

export function setInflightArtistRequest(key: string, promise: Promise<ArtistProfileRead>) {
    inflightArtistRequests.set(key, promise);
}

export function deleteInflightArtistRequest(key: string) {
    inflightArtistRequests.delete(key);
}

export function clearArtistCache() {
    artistCache.clear();
    inflightArtistRequests.clear();
}
