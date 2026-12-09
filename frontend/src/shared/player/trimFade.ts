import type { Trim } from "./trims.ts";
import type { PlayerEngine } from "./types.ts";

const TRIM_FADE_SECONDS = 1.5;
const FADE_TICK_MS = 50;

export function computeTrimFadeFactor(trim: Trim, timeSeconds: number, totalSeconds: number): number {
    let factor = 1;
    const fade = Math.min(TRIM_FADE_SECONDS, (trim.end - trim.start) / 4);
    if (trim.start > 0.05) {
        factor = Math.min(factor, Math.max(0, Math.min(1, (timeSeconds - trim.start) / fade)));
    }
    if (totalSeconds > 0 && trim.end < totalSeconds - 0.05) {
        factor = Math.min(factor, Math.max(0, Math.min(1, (trim.end - timeSeconds) / fade)));
    }
    return factor;
}

export type TrimFadeLoopOptions = {
    isActive: () => boolean
    getEngine: () => PlayerEngine | null
    getTrim: () => Trim | null
    getBaseVolume: () => number
    getPlaybackSnapshot: () => { time: number; stamp: number; total: number; isPlaying: boolean; isHeld: boolean }
}

export function startTrimFadeLoop(options: TrimFadeLoopOptions): ReturnType<typeof setInterval> {
    let appliedVolume = -1;

    return setInterval(() => {
        if (!options.isActive()) {
            return;
        }
        const engine = options.getEngine();
        if (!engine) {
            return;
        }
        const trim = options.getTrim();
        const snapshot = options.getPlaybackSnapshot();
        let factor = 1;
        if (trim && snapshot.isPlaying && !snapshot.isHeld) {
            const now = snapshot.time + (performance.now() - snapshot.stamp) / 1000;
            factor = computeTrimFadeFactor(trim, now, snapshot.total);
        }
        const volume = options.getBaseVolume() * factor;
        if (Math.abs(volume - appliedVolume) > 0.003) {
            appliedVolume = volume;
            engine.setVolume(volume);
        }
    }, FADE_TICK_MS);
}
