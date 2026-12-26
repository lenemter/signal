import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { describeAudioError } from "./audioError.ts";

function fakeAudio(code?: number): HTMLMediaElement {
    return {
        error: code === undefined ? null : ({ code } as MediaError),
    } as HTMLMediaElement;
}

describe("describeAudioError", () => {
    beforeEach(() => {
        vi.stubGlobal("fetch", vi.fn());
        Object.defineProperty(navigator, "onLine", { configurable: true, value: true });
    });

    afterEach(() => {
        vi.unstubAllGlobals();
        Object.defineProperty(navigator, "onLine", { configurable: true, value: true });
    });

    it("reports offline, aborted, and decode errors immediately", async () => {
        Object.defineProperty(navigator, "onLine", { configurable: true, value: false });
        expect(await describeAudioError(fakeAudio(2), "/api/stream/1")).toContain("интернету");

        Object.defineProperty(navigator, "onLine", { configurable: true, value: true });
        expect(await describeAudioError(fakeAudio(1), "/api/stream/1")).toContain("прервалась");
        expect(await describeAudioError(fakeAudio(3), "/api/stream/1")).toContain("декодировать");
    });

    it("probes same-origin audio urls and maps HTTP status codes", async () => {
        const fetchMock = vi.mocked(fetch);

        fetchMock.mockResolvedValueOnce(new Response(null, { status: 403 }));
        expect(await describeAudioError(fakeAudio(4), "/api/stream/1")).toContain("доступ");

        fetchMock.mockResolvedValueOnce(new Response(null, { status: 404 }));
        expect(await describeAudioError(fakeAudio(4), "/api/stream/1")).toContain("недост");

        fetchMock.mockResolvedValueOnce(new Response(null, { status: 429 }));
        expect(await describeAudioError(fakeAudio(4), "/api/stream/1")).toContain("ограничил");

        fetchMock.mockResolvedValueOnce(new Response(null, { status: 502 }));
        expect(await describeAudioError(fakeAudio(4), "/api/stream/1")).toContain("не отвечает");

        fetchMock.mockResolvedValueOnce(new Response(null, { status: 418 }));
        expect(await describeAudioError(fakeAudio(4), "/api/stream/1")).toContain("418");

        fetchMock.mockRejectedValueOnce(new TypeError("offline"));
        expect(await describeAudioError(fakeAudio(4), "/api/stream/1")).toContain("не отвечает");

        fetchMock.mockResolvedValueOnce(new Response(null, { status: 200 }));
        expect(await describeAudioError(fakeAudio(4), "/api/stream/1")).toContain("формат");
    });

    it("describes cross-origin network and generic errors without probing", async () => {
        expect(await describeAudioError(fakeAudio(2), "https://cdn.other.example/track.mp3")).toContain("оборвалась");
        expect(await describeAudioError(fakeAudio(4), "https://cdn.other.example/track.mp3")).toContain("недоступен");
        expect(fetch).not.toHaveBeenCalled();
    });
});
