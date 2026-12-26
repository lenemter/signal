import { beforeEach, describe, expect, it } from "vitest";
import { clearLikedCache, setLikedCache } from "../favorites.ts";
import { fallbackCover } from "../coverTemplates.ts";
import { trackFromFile, trackFromRead } from "./convert.ts";
import type { TrackRead } from "./types.ts";

function makeRead(overrides: Partial<TrackRead> = {}): TrackRead {
    return {
        id: 1,
        track_key: null,
        service: "yandex",
        service_id: "100",
        title: "Track One",
        artist: "Artist One",
        cover: "https://example.com/c.jpg",
        duration: 210,
        sources: ["ЯМ"],
        source: "ЯМ",
        edited: false,
        liked: false,
        playback: null,
        direct_audio_url: null,
        external_url: null,
        ...overrides,
    };
}

beforeEach(() => {
    clearLikedCache();
});

describe("trackFromRead", () => {
    it("maps fields and uses track_key when provided", () => {
        const track = trackFromRead(makeRead({
            track_key: "merged:1",
            artists: ["Artist One", "Artist Two"],
            artist_ids: ["1", "2"],
            direct_audio_url: "https://example.com/a.mp3",
            external_url: "https://example.com/t/1",
            source_keys: ["yandex:100"],
        }));
        expect(track).toMatchObject({
            id: "merged:1",
            title: "Track One",
            artist: "Artist One",
            artists: ["Artist One", "Artist Two"],
            artistIds: ["1", "2"],
            audioUrl: "https://example.com/a.mp3",
            externalUrl: "https://example.com/t/1",
            sourceKeys: ["yandex:100"],
        });
    });

    it("extracts artist from YouTube title when artist is blank and otherwise falls back to service name", () => {
        const yt = trackFromRead(makeRead({ service: "youtube", artist: "   ", title: "Daft Punk - Harder Better" }));
        expect(yt.artist).toBe("Daft Punk");

        const ym = trackFromRead(makeRead({ service: "yandex", artist: "", title: "No Dash" }));
        expect(ym.artist).toBe("Яндекс Музыка");
    });

    it("falls back to source array and deterministic cover when missing", () => {
        const track = trackFromRead(makeRead({ sources: [], cover: "" }));
        expect(track.sources).toEqual(["ЯМ"]);
        expect(track.cover).toBe(fallbackCover("100"));
    });

    it("reflects local liked cache", () => {
        const raw = makeRead({ liked: false });
        setLikedCache([trackFromRead(raw)]);
        expect(trackFromRead(raw).liked).toBe(true);
    });
});

describe("trackFromFile", () => {
    it("maps uploaded user file to a local track", () => {
        const track = trackFromFile({
            id: 7,
            name: "My Demo",
            type: "audio/mpeg",
            duration: 95,
            size: 1024,
            audioUrl: "/api/uploads/7/audio",
            isEdited: true,
            artist: "Me",
        });
        expect(track).toMatchObject({
            id: "local:7",
            title: "My Demo",
            artist: "Me",
            cover: fallbackCover(7),
            sources: ["ФАЙЛ"],
            source: "ФАЙЛ",
            edited: true,
            liked: false,
            service: "local",
            serviceId: "7",
            audioUrl: "/api/uploads/7/audio",
        });
    });
});
