import { beforeEach, describe, expect, it, vi } from "vitest";
import { loadUser } from "../api.ts";
import type { Track } from "../types.ts";
import { clearSessionStorage, loadSession, saveSession } from "./session.ts";

vi.mock("../api.ts", () => ({
    loadUser: vi.fn(),
}));

function makeTrack(n: number, overrides: Partial<Track> = {}): Track {
    return {
        id: `yandex:${n}`,
        title: `Track ${n}`,
        artist: "Artist",
        cover: "",
        duration: 180,
        sources: ["ЯМ"],
        source: "ЯМ",
        service: "yandex",
        serviceId: String(n),
        liked: true,
        ...overrides,
    };
}

describe("player session storage", () => {
    beforeEach(() => {
        vi.mocked(loadUser).mockReturnValue({ name: "Alice", email: "alice@example.com" });
    });

    it("saves a window of tracks around the current index and strips transient fields", () => {
        const queue = Array.from({ length: 10 }, (_, i) => makeTrack(i));
        saveSession(queue, 5, "seed-1");

        const loaded = loadSession();
        expect(loaded?.waveSeed).toBe("seed-1");
        expect(loaded?.queue.map((t) => t.serviceId)).toEqual(["2", "3", "4", "5", "6", "7", "8"]);
        expect(loaded?.index).toBe(3);
        expect("liked" in (loaded?.queue[0] ?? {})).toBe(false);
    });

    it("scopes sessions per user and ignores invalid or empty storage", () => {
        saveSession([makeTrack(1)], 0);

        vi.mocked(loadUser).mockReturnValue({ name: "Bob", email: "bob@example.com" });
        expect(loadSession()).toBeNull();

        localStorage.setItem("signal-player-session:bob@example.com", "{not-json");
        expect(loadSession()).toBeNull();

        localStorage.setItem("signal-player-session:bob@example.com", JSON.stringify({ queue: [], index: 0 }));
        expect(loadSession()).toBeNull();

        localStorage.setItem("signal-player-session:bob@example.com", JSON.stringify({ queue: [makeTrack(1)], index: 99 }));
        expect(loadSession()?.index).toBe(0);
    });

    it("clears only session keys", () => {
        saveSession([makeTrack(1)], 0);
        localStorage.setItem("keep-me", "yes");

        clearSessionStorage();
        expect(loadSession()).toBeNull();
        expect(localStorage.getItem("keep-me")).toBe("yes");
    });
});
