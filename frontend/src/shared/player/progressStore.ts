import { useSyncExternalStore } from "react";

export type PlayerProgress = {
    currentTime: number
    duration: number
}

let state: PlayerProgress = { currentTime: 0, duration: 0 };
const listeners = new Set<() => void>();

export function getPlayerProgress(): PlayerProgress {
    return state;
}

export function setPlayerProgress(currentTime: number, duration?: number): void {
    const nextDuration = duration !== undefined ? duration : state.duration;
    if (state.currentTime === currentTime && state.duration === nextDuration) {
        return;
    }
    state = { currentTime, duration: nextDuration };
    for (const listener of listeners) {
        listener();
    }
}

function subscribe(listener: () => void): () => void {
    listeners.add(listener);
    return () => listeners.delete(listener);
}

function getSnapshot(): PlayerProgress {
    return state;
}

export function usePlayerProgress(): PlayerProgress {
    return useSyncExternalStore(subscribe, getSnapshot);
}
