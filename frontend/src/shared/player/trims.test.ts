import { beforeEach, describe, expect, it, vi } from "vitest";
import { deleteTrackTrim, fetchTrackTrims, loadUser, upsertTrackTrim } from "../api.ts";
import type { Track } from "../types.ts";
import { clearTrimsCache, dropTrim, getTrim, playedDuration, saveTrim, syncTrims } from "./trims.ts";

vi.mock("../api.ts", () => ({
    deleteTrackTrim: vi.fn(),
    fetchTrackTrims: vi.fn(),
    loadUser: vi.fn(),
    upsertTrackTrim: vi.fn(),
}));

function makeTrack(id = "1", overrides: Partial<Track> = {}): Track {
    return {
        id: `yandex:${id}`,
        title: "Song",
        artist: "Artist",
        cover: "",
        duration: 180,
        sources: ["ЯМ"],
        source: "ЯМ",
        service: "yandex",
        serviceId: id,
        ...overrides,
    };
}

describe("trims store", () => {
    beforeEach(() => {
        vi.mocked(deleteTrackTrim).mockReset();
        vi.mocked(fetchTrackTrims).mockReset();
        vi.mocked(loadUser).mockReset();
        vi.mocked(upsertTrackTrim).mockReset();
        clearTrimsCache();
        vi.mocked(loadUser).mockReturnValue({ name: "Alice", email: "alice@example.com" });
    });

    it("validates user and bounds before saving", async () => {
        const track = makeTrack();
        vi.mocked(loadUser).mockReturnValueOnce(null);
        await expect(saveTrim(track, 5, 20, 100)).rejects.toThrow("нельзя обрезать");

        await expect(saveTrim(makeTrack("1", { service: undefined }), 5, 20, 100)).rejects.toThrow("нельзя обрезать");
        await expect(saveTrim(track, Number.NaN, 20, 100)).rejects.toThrow("Некорректные границы");
        await expect(saveTrim(track, 5, 20, 0)).rejects.toThrow("Некорректные границы");
        await expect(saveTrim(track, 30, 10, 100)).rejects.toThrow("Некорректные границы");
    });

    it("clamps bounds and treats full clamped range as a reset", async () => {
        vi.mocked(upsertTrackTrim).mockResolvedValueOnce({} as never);
        vi.mocked(deleteTrackTrim).mockResolvedValueOnce(undefined);
        const track = makeTrack();

        await saveTrim(track, -5, 50, 100);
        expect(upsertTrackTrim).toHaveBeenCalledWith("yandex", "1", 0, 50);

        await saveTrim(track, -5, 120, 100);
        expect(deleteTrackTrim).toHaveBeenCalledWith("yandex", "1");
        expect(getTrim(track)).toBeNull();
    });

    it("saves trimmed range and updates playedDuration, then resets when close to full length", async () => {
        vi.mocked(upsertTrackTrim).mockResolvedValueOnce({} as never);
        vi.mocked(deleteTrackTrim).mockResolvedValueOnce(undefined);
        const track = makeTrack();

        await saveTrim(track, 10, 50.4, 100);
        expect(upsertTrackTrim).toHaveBeenCalledWith("yandex", "1", 10, 50.4);
        expect(getTrim(track)).toEqual({ start: 10, end: 50.4 });
        expect(playedDuration(track, 100)).toBe(40);

        await saveTrim(track, 0.2, 99.8, 100);
        expect(deleteTrackTrim).toHaveBeenCalledWith("yandex", "1");
        expect(getTrim(track)).toBeNull();
        expect(playedDuration(track, 100)).toBe(100);
    });

    it("rolls back optimistic trim if server upsert fails", async () => {
        vi.mocked(upsertTrackTrim).mockResolvedValueOnce({} as never);
        vi.mocked(upsertTrackTrim).mockRejectedValueOnce(new Error("boom"));
        const track = makeTrack();

        await saveTrim(track, 10, 60, 100);
        await expect(saveTrim(track, 20, 50, 100)).rejects.toThrow("boom");
        expect(getTrim(track)).toEqual({ start: 10, end: 60 });
    });

    it("preserves queued optimistic edits during syncTrims and drops invalid server entries", async () => {
        let resolveUpsert!: () => void;
        vi.mocked(upsertTrackTrim).mockReturnValueOnce(new Promise((resolve) => {
            resolveUpsert = () => resolve({} as never);
        }));
        vi.mocked(fetchTrackTrims).mockResolvedValueOnce([
            { track_key: "yandex:1", service: "yandex", service_id: "1", start: 1, end: 2, updated_at: "" },
            { track_key: "yandex:2", service: "yandex", service_id: "2", start: 5, end: 50, updated_at: "" },
            { track_key: "yandex:bad", service: "yandex", service_id: "bad", start: 10, end: 10, updated_at: "" },
        ]);

        const saving = saveTrim(makeTrack("1"), 15, 45, 100);
        await syncTrims();

        expect(getTrim(makeTrack("1"))).toEqual({ start: 15, end: 45 });
        expect(getTrim(makeTrack("2"))).toEqual({ start: 5, end: 50 });
        expect(getTrim(makeTrack("bad"))).toBeNull();

        resolveUpsert();
        await saving;

        dropTrim("yandex", "2");
        expect(getTrim(makeTrack("2"))).toBeNull();
    });
});
