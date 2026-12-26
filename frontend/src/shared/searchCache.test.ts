import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
    clearSearchCache,
    getFreshSearchCache,
    getSearchCacheKey,
    inFlightSearchRequests,
    setSearchCache,
    type CachedSearch,
} from "./searchCache.ts";

function makeEntry(timestamp = Date.now()): CachedSearch {
    return {
        tracks: [],
        albums: [],
        artists: [],
        playlists: [],
        errors: [],
        offsets: { all: 0, track: 0, album: 0, artist: 0, playlist: 0 },
        hasMore: { all: false, track: false, album: false, artist: false, playlist: false },
        timestamp,
    };
}

describe("searchCache", () => {
    beforeEach(() => {
        clearSearchCache();
        vi.useFakeTimers();
        vi.setSystemTime(new Date("2026-01-01T00:00:00Z"));
    });

    afterEach(() => {
        vi.useRealTimers();
    });

    it("builds normalized keys with sorted services or default when disconnected", () => {
        expect(getSearchCacheKey("  Hello World ", true, ["youtube", "yandex"])).toBe("hello world|yandex,youtube");
        expect(getSearchCacheKey("Hello", false, ["youtube"])).toBe("hello|default");
    });

    it("returns fresh cache entries and evicts expired ones after TTL", () => {
        const entry = makeEntry(Date.now());
        setSearchCache("k", entry);
        expect(getFreshSearchCache("k")).toBe(entry);

        vi.advanceTimersByTime(5 * 60 * 1000 + 1);
        expect(getFreshSearchCache("k")).toBeNull();
    });

    it("evicts oldest entry when exceeding max cache size", () => {
        for (let i = 0; i < 31; i++) {
            setSearchCache(`key-${i}`, makeEntry(Date.now()));
        }
        expect(getFreshSearchCache("key-0")).toBeNull();
        expect(getFreshSearchCache("key-1")).not.toBeNull();
        expect(getFreshSearchCache("key-30")).not.toBeNull();
    });

    it("clears both cached entries and in-flight requests", () => {
        setSearchCache("a", makeEntry());
        inFlightSearchRequests.set("a", Promise.resolve({
            query: "a",
            tracks: [],
            albums: [],
            artists: [],
            playlists: [],
            errors: [],
        }));

        clearSearchCache();
        expect(getFreshSearchCache("a")).toBeNull();
        expect(inFlightSearchRequests.size).toBe(0);
    });
});
