import { beforeEach, describe, expect, it, vi } from "vitest";
import { likeTrack, unlikeTrack } from "./api.ts";
import {
    clearLikedCache,
    getLikedTracks,
    isLikeHidden,
    isTrackLiked,
    setLikedCache,
    setTrackLiked,
    syncLikedCache,
} from "./favorites.ts";
import type { Track } from "./types.ts";

vi.mock("./api.ts", () => ({
    likeTrack: vi.fn(),
    unlikeTrack: vi.fn(),
}));

function makeTrack(id: string, overrides: Partial<Track> = {}): Track {
    return {
        id: `yandex:${id}`,
        title: `Track ${id}`,
        artist: "Artist",
        cover: "https://example.com/c.jpg",
        duration: 180,
        sources: ["ЯМ"],
        source: "ЯМ",
        service: "yandex",
        serviceId: id,
        ...overrides,
    };
}

describe("favorites store", () => {
    beforeEach(() => {
        clearLikedCache();
    });

    it("preserves order in liked cache and exposes liked flags", () => {
        const a = makeTrack("1");
        const b = makeTrack("2");
        setLikedCache([a, b]);

        expect(getLikedTracks().map((t) => t.serviceId)).toEqual(["1", "2"]);
        expect(isTrackLiked("yandex", "1")).toBe(true);
        expect(isTrackLiked("yandex", "3")).toBe(false);
    });

    it("optimistically likes a track and sends persistable metadata", async () => {
        vi.mocked(likeTrack).mockResolvedValueOnce({} as never);
        const track = makeTrack("1", { cover: "blob:temp" });

        await setTrackLiked(track, true);
        expect(isTrackLiked("yandex", "1")).toBe(true);
        expect(likeTrack).toHaveBeenCalledWith("yandex", "1", {
            title: "Track 1",
            artist: "Artist",
            cover: undefined,
            duration: 180,
        });
    });

    it("hides non-local tracks after unliking and clears hidden state when re-liked", async () => {
        vi.mocked(unlikeTrack).mockResolvedValueOnce({} as never);
        vi.mocked(likeTrack).mockResolvedValueOnce({} as never);
        const track = makeTrack("1");
        setLikedCache([track]);

        await setTrackLiked(track, false);
        expect(isTrackLiked("yandex", "1")).toBe(false);
        expect(isLikeHidden("yandex", "1")).toBe(true);

        await setTrackLiked(track, true);
        expect(isTrackLiked("yandex", "1")).toBe(true);
        expect(isLikeHidden("yandex", "1")).toBe(false);
    });

    it("does not hide local tracks after unliking", async () => {
        vi.mocked(unlikeTrack).mockResolvedValueOnce({} as never);
        const local = makeTrack("7", { id: "local:7", service: "local", serviceId: "7" });
        setLikedCache([local]);

        await setTrackLiked(local, false);
        expect(isTrackLiked("local", "7")).toBe(false);
        expect(isLikeHidden("local", "7")).toBe(false);
    });

    it("rolls back optimistic change if API call fails", async () => {
        vi.mocked(unlikeTrack).mockRejectedValueOnce(new Error("fail"));
        const track = makeTrack("1");
        setLikedCache([track]);

        await expect(setTrackLiked(track, false)).rejects.toThrow("fail");
        expect(isTrackLiked("yandex", "1")).toBe(true);
        expect(isLikeHidden("yandex", "1")).toBe(false);
    });

    it("replaces cache on syncLikedCache", async () => {
        const synced = makeTrack("9");
        await syncLikedCache(async () => [synced]);
        expect(getLikedTracks().map((t) => t.serviceId)).toEqual(["9"]);
    });
});
