import { describe, expect, it } from "vitest";
import { getTrackIdentity, getTrackKey, persistableCover, snapshotTrack, toTrackRef, trackFromSource } from "./track.ts";
import type { Track } from "./types.ts";

function makeTrack(overrides: Partial<Track> = {}): Track {
    return {
        id: "demo-1",
        title: "Song Title",
        artist: "Artist Name",
        cover: "https://example.com/cover.jpg",
        duration: 180,
        sources: ["ЯМ", "SP"],
        sourceKeys: ["yandex:1", "spotify:abc:def"],
        source: "ЯМ",
        service: "yandex",
        serviceId: "1",
        audioUrl: "https://example.com/audio.mp3",
        externalUrl: "https://music.yandex.ru/track/1",
        liked: true,
        unavailable: "reason",
        ...overrides,
    };
}

describe("getTrackKey", () => {
    it("uses service:serviceId when present and falls back to id", () => {
        expect(getTrackKey(makeTrack())).toBe("yandex:1");
        expect(getTrackKey(makeTrack({ service: undefined, serviceId: undefined }))).toBe("demo-1");
    });
});

describe("getTrackIdentity", () => {
    it("normalizes case, Russian ё, and punctuation", () => {
        const a = makeTrack({ artist: "Ёлка", title: "Прованс (Live)!" });
        const b = makeTrack({ artist: "елка", title: "  прованс live  " });
        expect(getTrackIdentity(a)).toBe(getTrackIdentity(b));
        expect(getTrackIdentity(a)).toBe("елка|прованс live");
    });

    it("falls back to track key when normalized title is empty", () => {
        expect(getTrackIdentity(makeTrack({ title: "!!!" }))).toBe("yandex:1");
    });
});

describe("trackFromSource", () => {
    it("returns the original track when selecting the current source", () => {
        const track = makeTrack();
        expect(trackFromSource(track, "ЯМ")).toBe(track);
    });

    it("returns a variant with updated service, serviceId, source and cleared urls", () => {
        const track = makeTrack();
        const variant = trackFromSource(track, "SP");
        expect(variant).toMatchObject({
            service: "spotify",
            serviceId: "abc:def",
            source: "SP",
        });
        expect(variant?.audioUrl).toBeUndefined();
        expect(variant?.externalUrl).toBeUndefined();
    });

    it("returns null for missing or malformed source keys", () => {
        expect(trackFromSource(makeTrack(), "YT")).toBeNull();
        expect(trackFromSource(makeTrack({ sourceKeys: ["invalid"] }), "ЯМ")).toBeNull();
        expect(trackFromSource(makeTrack({ sourceKeys: [":123"] }), "ЯМ")).toBeNull();
    });
});

describe("snapshotTrack", () => {
    it("removes transient liked and unavailable fields", () => {
        const snap = snapshotTrack(makeTrack());
        expect("liked" in snap).toBe(false);
        expect("unavailable" in snap).toBe(false);
        expect(snap.audioUrl).toBe("https://example.com/audio.mp3");
    });

    it("removes audioUrl for local tracks", () => {
        const snap = snapshotTrack(makeTrack({ service: "local", audioUrl: "blob:local" }));
        expect("audioUrl" in snap).toBe(false);
    });
});

describe("persistableCover", () => {
    it("filters out data and blob urls", () => {
        expect(persistableCover("https://example.com/c.jpg")).toBe("https://example.com/c.jpg");
        expect(persistableCover("data:image/png;base64,abc")).toBeUndefined();
        expect(persistableCover("blob:http://localhost/1")).toBeUndefined();
        expect(persistableCover(undefined)).toBeUndefined();
    });
});

describe("toTrackRef", () => {
    it("returns null when service info is missing", () => {
        expect(toTrackRef(makeTrack({ service: undefined }))).toBeNull();
    });

    it("converts track to TrackRef with persistable cover", () => {
        expect(toTrackRef(makeTrack({ cover: "blob:abc" }))).toEqual({
            service: "yandex",
            service_id: "1",
            title: "Song Title",
            artist: "Artist Name",
            cover: undefined,
            duration: 180,
        });
    });
});
