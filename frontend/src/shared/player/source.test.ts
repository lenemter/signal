import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, fetchTrack } from "../api.ts";
import { getUploadAudioUrl } from "../library.ts";
import type { TrackRead } from "../music/types.ts";
import type { Track } from "../types.ts";
import { prefetchSource, resolveSource } from "./source.ts";

vi.mock("../api.ts", async () => {
    const actual = await vi.importActual<typeof import("../api.ts")>("../api.ts");
    return {
        ...actual,
        fetchTrack: vi.fn(),
    };
});

vi.mock("../library.ts", () => ({
    getUploadAudioUrl: vi.fn(),
}));

function makeTrack(overrides: Partial<Track> = {}): Track {
    return {
        id: "yandex:1",
        title: "Track",
        artist: "Artist",
        cover: "",
        duration: 180,
        sources: ["ЯМ"],
        source: "ЯМ",
        service: "yandex",
        serviceId: "1",
        ...overrides,
    };
}

function makeInfo(overrides: Partial<TrackRead> = {}): TrackRead {
    return {
        id: 1,
        track_key: null,
        service: "yandex",
        service_id: "1",
        title: "Track",
        artist: "Artist",
        cover: "",
        duration: 180,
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

describe("resolveSource", () => {
    beforeEach(() => {
        vi.useFakeTimers();
    });

    afterEach(() => {
        vi.useRealTimers();
    });

    it("resolves direct audioUrl, local uploads, and demo tracks", async () => {
        expect(await resolveSource(makeTrack({ audioUrl: "https://cdn/a.mp3" }))).toEqual({
            kind: "audio",
            src: "https://cdn/a.mp3",
        });

        vi.mocked(getUploadAudioUrl).mockResolvedValueOnce("/api/uploads/5/audio");
        expect(await resolveSource(makeTrack({ service: "local", serviceId: "5" }))).toEqual({
            kind: "audio",
            src: "/api/uploads/5/audio",
        });

        vi.mocked(getUploadAudioUrl).mockResolvedValueOnce(undefined);
        expect(await resolveSource(makeTrack({ service: "local", serviceId: "6" }))).toMatchObject({
            kind: "unsupported",
        });

        expect(await resolveSource(makeTrack({ service: undefined, serviceId: undefined }))).toMatchObject({
            kind: "unsupported",
        });
    });

    it("maps API 404 to unsupported with externalUrl and rethrows other errors", async () => {
        vi.mocked(fetchTrack).mockRejectedValueOnce(new ApiError("missing", 404));
        expect(await resolveSource(makeTrack({ externalUrl: "https://music.example/1" }))).toMatchObject({
            kind: "unsupported",
            externalUrl: "https://music.example/1",
        });

        vi.mocked(fetchTrack).mockRejectedValueOnce(new ApiError("server", 500));
        await expect(resolveSource(makeTrack())).rejects.toThrow("server");
    });

    it("maps playback kinds including direct url with embedded fallback", async () => {
        vi.mocked(fetchTrack).mockResolvedValueOnce(makeInfo({
            direct_audio_url: "https://cdn/direct.mp3",
            playback: { kind: "youtube_iframe", ref: "vid123" },
        }));
        expect(await resolveSource(makeTrack())).toEqual({
            kind: "audio",
            src: "https://cdn/direct.mp3",
            fallback: { kind: "youtube", src: "vid123" },
        });

        vi.mocked(fetchTrack).mockResolvedValueOnce(makeInfo({
            playback: { kind: "soundcloud_widget", ref: "sc-ref" },
        }));
        expect(await resolveSource(makeTrack())).toEqual({ kind: "soundcloud", src: "sc-ref" });

        vi.mocked(fetchTrack).mockResolvedValueOnce(makeInfo({
            playback: { kind: "spotify_sdk", ref: "spotify:track:1" },
        }));
        expect(await resolveSource(makeTrack())).toEqual({ kind: "spotify", src: "spotify:track:1" });

        vi.mocked(fetchTrack).mockResolvedValueOnce(makeInfo({
            stream_url: "/api/stream/1",
            playback: { kind: "audio_stream", ref: "ref" },
        }));
        expect(await resolveSource(makeTrack())).toEqual({
            kind: "audio",
            src: "/api/stream/1",
            fallback: undefined,
        });

        vi.mocked(fetchTrack).mockResolvedValueOnce(makeInfo({
            external_url: "https://ext/1",
        }));
        expect(await resolveSource(makeTrack())).toMatchObject({
            kind: "unsupported",
            externalUrl: "https://ext/1",
        });
    });

    it("reuses fresh prefetched source and refetches after TTL", async () => {
        const track = makeTrack({ serviceId: "prefetch-1" });
        vi.mocked(fetchTrack).mockResolvedValue(makeInfo({
            service_id: "prefetch-1",
            direct_audio_url: "https://cdn/p.mp3",
        }));

        prefetchSource(track);
        prefetchSource(track); // deduplicated within TTL
        expect(fetchTrack).toHaveBeenCalledTimes(1);

        expect(await resolveSource(track)).toEqual({
            kind: "audio",
            src: "https://cdn/p.mp3",
            fallback: undefined,
        });
        expect(fetchTrack).toHaveBeenCalledTimes(1);

        prefetchSource(track);
        expect(fetchTrack).toHaveBeenCalledTimes(2);

        vi.advanceTimersByTime(10 * 60 * 1000 + 1);
        await resolveSource(track);
        expect(fetchTrack).toHaveBeenCalledTimes(3);
    });
});
