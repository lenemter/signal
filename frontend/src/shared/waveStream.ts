import type { Track } from "./types.ts";
import { getTrackKey } from "./favorites.ts";

export function seededShuffle<T>(items: T[], seedText: string) {
    let seed = 0;
    for (let i = 0; i < seedText.length; i++) {
        seed = (seed * 31 + seedText.charCodeAt(i)) >>> 0;
    }
    const random = () => {
        seed = (seed * 1664525 + 1013904223) >>> 0;
        return seed / 4294967296;
    };
    const result = [...items];
    for (let i = result.length - 1; i > 0; i--) {
        const j = Math.floor(random() * (i + 1));
        [result[i], result[j]] = [result[j], result[i]];
    }
    return result;
}

export type WaveStreamOptions = {
    onLowBuffer?: (seenKeys: string[]) => void
}

export function createWaveStream(
    initialTracks: Track[],
    seed: string,
    recentTracks: Track[] = [],
    options?: WaveStreamOptions,
) {
    let pool = [...initialTracks];
    let round = 0;
    let order = [...pool];
    let cursor = 0;
    const avoidCount = Math.min(3, Math.max(0, pool.length - 1));
    const recentKeys: string[] = avoidCount > 0 ? recentTracks.map(getTrackKey).slice(-avoidCount) : [];
    const seenKeys = new Set<string>(recentTracks.map(getTrackKey));
    if (recentKeys.length > 0) {
        nextRound();
    }

    function nextRound() {
        round += 1;
        const shuffled = seededShuffle(pool, seed + ":" + round);
        const fresh = shuffled.filter((track) => !recentKeys.includes(getTrackKey(track)));
        const repeated = shuffled.filter((track) => recentKeys.includes(getTrackKey(track)));
        order = [...fresh, ...repeated];
        cursor = 0;
    }

    function appendTracks(newTracks: Track[]) {
        const known = new Set(pool.map(getTrackKey));
        const added: Track[] = [];
        for (const track of newTracks) {
            const key = getTrackKey(track);
            if (!known.has(key) && !seenKeys.has(key)) {
                known.add(key);
                added.push(track);
            }
        }
        if (added.length > 0) {
            pool = [...pool, ...added];
            order = [...order, ...added];
        }
    }

    function take(count: number): Track[] {
        const result: Track[] = [];
        if (pool.length === 0) {
            return result;
        }
        while (result.length < count) {
            if (cursor >= order.length) {
                nextRound();
            }
            const track = order[cursor];
            cursor += 1;
            const key = getTrackKey(track);
            result.push(track);
            seenKeys.add(key);
            recentKeys.push(key);
            while (recentKeys.length > avoidCount) {
                recentKeys.shift();
            }
        }
        if (order.length - cursor <= 5) {
            options?.onLowBuffer?.([...seenKeys]);
        }
        return result;
    }

    return { take, appendTracks, canRepeat: pool.length > 1 };
}
