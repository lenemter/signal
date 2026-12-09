import type { Track } from "../types.ts";
import { loadUser } from "../api.ts";
import { snapshotTrack } from "../track.ts";

export type PlayerSession = {
    queue: Track[]
    index: number
    waveSeed?: string
}

const SESSION_PREFIX = "signal-player-session:";
const KEEP_AROUND = 3;

function storageKey() {
    return SESSION_PREFIX + (loadUser()?.email ?? "guest");
}

export function clearSessionStorage() {
    try {
        for (let i = localStorage.length - 1; i >= 0; i -= 1) {
            const key = localStorage.key(i);
            if (key && key.startsWith(SESSION_PREFIX)) {
                localStorage.removeItem(key);
            }
        }
    } catch {
        return;
    }
}

export function loadSession(): PlayerSession | null {
    try {
        const value = JSON.parse(localStorage.getItem(storageKey()) ?? "null");
        if (!value || !Array.isArray(value.queue) || value.queue.length === 0) {
            return null;
        }
        const index = Math.min(Math.max(0, Number(value.index) || 0), value.queue.length - 1);
        return { queue: value.queue, index, waveSeed: typeof value.waveSeed === "string" ? value.waveSeed : undefined };
    } catch {
        return null;
    }
}

export function saveSession(queue: Track[], index: number, waveSeed?: string) {
    if (queue.length === 0 || !queue[index]) {
        return;
    }
    const start = Math.max(0, index - KEEP_AROUND);
    const windowed = queue.slice(start, index + KEEP_AROUND + 1).map((track) => snapshotTrack(track));
    try {
        localStorage.setItem(storageKey(), JSON.stringify({ queue: windowed, index: index - start, waveSeed }));
    } catch {
        return;
    }
}
