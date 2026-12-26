import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { computeTrimFadeFactor, startTrimFadeLoop } from "./trimFade.ts";
import type { PlayerEngine } from "./types.ts";

describe("computeTrimFadeFactor", () => {
    it("returns 1 across the middle and when there are no trim edges", () => {
        expect(computeTrimFadeFactor({ start: 0, end: 100 }, 50, 100)).toBe(1);
        expect(computeTrimFadeFactor({ start: 0, end: 100 }, 0.1, 100)).toBe(1);
        expect(computeTrimFadeFactor({ start: 10, end: 90 }, 50, 100)).toBe(1);
    });

    it("fades in at trimmed start and out at trimmed end", () => {
        expect(computeTrimFadeFactor({ start: 10, end: 90 }, 10, 100)).toBe(0);
        expect(computeTrimFadeFactor({ start: 10, end: 90 }, 10.75, 100)).toBeCloseTo(0.5);
        expect(computeTrimFadeFactor({ start: 10, end: 90 }, 11.5, 100)).toBe(1);

        expect(computeTrimFadeFactor({ start: 10, end: 90 }, 89.25, 100)).toBeCloseTo(0.5);
        expect(computeTrimFadeFactor({ start: 10, end: 90 }, 90, 100)).toBe(0);
        expect(computeTrimFadeFactor({ start: 10, end: 90 }, 92, 100)).toBe(0);
    });

    it("caps fade duration to a quarter of short trims", () => {
        // Trim length 2s -> fade = 0.5s
        expect(computeTrimFadeFactor({ start: 10, end: 12 }, 10.25, 100)).toBeCloseTo(0.5);
        expect(computeTrimFadeFactor({ start: 10, end: 12 }, 10.5, 100)).toBe(1);
        expect(computeTrimFadeFactor({ start: 10, end: 12 }, 11.75, 100)).toBeCloseTo(0.5);
    });
});

describe("startTrimFadeLoop", () => {
    beforeEach(() => {
        vi.useFakeTimers();
    });

    afterEach(() => {
        vi.useRealTimers();
    });

    it("updates engine volume only when active and value changes noticeably", () => {
        const setVolume = vi.fn();
        const engine = { setVolume } as unknown as PlayerEngine;
        let active = true;
        let time = 10;
        let isHeld = false;

        const timer = startTrimFadeLoop({
            isActive: () => active,
            getEngine: () => engine,
            getTrim: () => ({ start: 10, end: 90 }),
            getBaseVolume: () => 0.8,
            getPlaybackSnapshot: () => ({
                time,
                stamp: performance.now(),
                total: 100,
                isPlaying: true,
                isHeld,
            }),
        });

        vi.advanceTimersByTime(50);
        expect(setVolume).toHaveBeenCalledTimes(1);
        expect(setVolume.mock.calls[0][0]).toBeCloseTo(0, 1);

        // No change when paused/held restores full volume
        isHeld = true;
        vi.advanceTimersByTime(50);
        expect(setVolume).toHaveBeenLastCalledWith(0.8);

        // Repeating tick with same volume should not call setVolume again
        vi.advanceTimersByTime(100);
        expect(setVolume).toHaveBeenCalledTimes(2);

        // Inactive skips updates
        active = false;
        isHeld = false;
        time = 10;
        vi.advanceTimersByTime(100);
        expect(setVolume).toHaveBeenCalledTimes(2);

        clearInterval(timer);
    });
});
