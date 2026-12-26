import { describe, expect, it, vi } from "vitest";
import { searchMusic } from "../api.ts";
import type { MusicSearchResponse, TrackRead } from "../music/types.ts";
import type { Track } from "../types.ts";
import { findAlternatives } from "./alternatives.ts";

vi.mock("../api.ts", () => ({
    searchMusic: vi.fn(),
}));

function makeRead(overrides: Partial<TrackRead>): TrackRead {
    return {
        id: 1,
        track_key: null,
        service: "spotify",
        service_id: "s1",
        title: "Blinding Lights",
        artist: "The Weeknd",
        cover: "",
        duration: 200,
        sources: ["SP"],
        source: "SP",
        edited: false,
        liked: false,
        playback: null,
        direct_audio_url: null,
        external_url: null,
        ...overrides,
    };
}

function makeTrack(overrides: Partial<Track> = {}): Track {
    return {
        id: "yandex:1",
        title: "Blinding Lights (Official Audio)",
        artist: "The Weeknd",
        cover: "",
        duration: 200,
        sources: ["ЯМ"],
        source: "ЯМ",
        service: "yandex",
        serviceId: "1",
        ...overrides,
    };
}

function responseOf(tracks: TrackRead[]): MusicSearchResponse {
    return { query: "", tracks, albums: [], artists: [], playlists: [], errors: [] };
}

describe("findAlternatives", () => {
    it("skips local tracks and tracks without title", async () => {
        expect(await findAlternatives(makeTrack({ service: "local" }))).toEqual([]);
        expect(await findAlternatives(makeTrack({ title: "" }))).toEqual([]);
        expect(searchMusic).not.toHaveBeenCalled();
    });

    it("filters same source, variant versions, and duration mismatches, then sorts cross-service first and caps at 3", async () => {
        vi.mocked(searchMusic).mockResolvedValueOnce(responseOf([
            makeRead({ service: "yandex", service_id: "1", duration: 200 }), // same source
            makeRead({ service: "spotify", service_id: "remix", title: "Blinding Lights Remix", duration: 200 }), // variant
            makeRead({ service: "spotify", service_id: "long", duration: 260 }), // duration diff > max(15, 16)
            makeRead({ service: "youtube", service_id: "yt-far", duration: 212 }), // diff 12, diff service
            makeRead({ service: "yandex", service_id: "ym-exact", duration: 200 }), // diff 0, same service
            makeRead({ service: "spotify", service_id: "sp-close", duration: 202 }), // diff 2, diff service
            makeRead({ service: "vk", service_id: "vk-mid", duration: 206 }), // diff 6, diff service
            makeRead({ service: "spotify", service_id: "sp-wrong", title: "Completely Different", duration: 200 }),
        ]));

        const results = await findAlternatives(makeTrack());
        expect(results.map((t) => `${t.service}:${t.serviceId}`)).toEqual([
            "spotify:sp-close",
            "vk:vk-mid",
            "youtube:yt-far",
        ]);
    });
});
