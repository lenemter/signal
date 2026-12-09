import type { Track } from "../types.ts";
import { deleteTrackTrim, fetchTrackTrims, loadUser, upsertTrackTrim } from "../api.ts";
import { createSyncedStore } from "../syncedStore.ts";
import { getTrackKey } from "../track.ts";

export type Trim = {
    start: number
    end: number
}

export const MIN_TRIM_LENGTH = 3;

const store = createSyncedStore<Record<string, Trim>>(() => ({}));
const queued = new Map<string, Promise<void>>();
let confirmed: Record<string, Trim> = {};
let epoch = 0;

export const subscribeTrims = store.subscribe;

function setKey(key: string, trim: Trim | undefined) {
    const next = { ...store.get() };
    if (trim) {
        next[key] = trim;
    } else {
        delete next[key];
    }
    store.set(next);
}

export function syncTrims(): Promise<void> {
    return store.sync(async (isStale) => {
        const items = await fetchTrackTrims();
        if (isStale()) {
            return;
        }
        const serverMap: Record<string, Trim> = {};
        for (const item of items) {
            if (item.end > item.start) {
                serverMap[item.track_key] = { start: item.start, end: item.end };
            }
        }
        confirmed = serverMap;

        const merged = { ...serverMap };
        const current = store.get();
        for (const key of queued.keys()) {
            if (current[key]) {
                merged[key] = current[key];
            } else {
                delete merged[key];
            }
        }
        return merged;
    });
}

export function clearTrimsCache() {
    epoch += 1;
    queued.clear();
    confirmed = {};
    store.clear();
}

export function dropTrim(service: string, serviceId: string) {
    const key = `${service}:${serviceId}`;
    delete confirmed[key];
    setKey(key, undefined);
}

export function getTrim(track: Track | undefined): Trim | null {
    if (!track) {
        return null;
    }
    const trim = store.get()[getTrackKey(track)];
    return trim && trim.end > trim.start ? trim : null;
}

export function saveTrim(track: Track, start: number, end: number, duration: number): Promise<void> {
    if (!loadUser() || !track.service || !track.serviceId) {
        return Promise.reject(new Error("Этот трек нельзя обрезать"));
    }
    if (!Number.isFinite(start) || !Number.isFinite(end) || !Number.isFinite(duration) || duration <= 0) {
        return Promise.reject(new Error("Некорректные границы обрезки"));
    }

    const clampedStart = Math.max(0, start);
    const clampedEnd = Math.min(duration, end);
    const isReset = clampedStart <= 0.5 && clampedEnd >= duration - 0.5;
    if (!isReset && clampedEnd <= clampedStart) {
        return Promise.reject(new Error("Некорректные границы обрезки"));
    }

    const { service, serviceId } = track;
    const key = getTrackKey(track);
    const nextTrim = isReset ? null : { start: clampedStart, end: clampedEnd };
    const saveEpoch = epoch;

    setKey(key, nextTrim ?? undefined);

    const task = (queued.get(key) ?? Promise.resolve())
        .catch(() => undefined)
        .then(async () => {
            if (nextTrim === null) {
                await deleteTrackTrim(service, serviceId);
            } else {
                await upsertTrackTrim(service, serviceId, nextTrim.start, nextTrim.end);
            }
            if (epoch === saveEpoch) {
                if (nextTrim === null) {
                    delete confirmed[key];
                } else {
                    confirmed[key] = nextTrim;
                }
            }
        })
        .catch((err) => {
            if (epoch === saveEpoch && (store.get()[key] ?? null) === nextTrim) {
                setKey(key, confirmed[key]);
            }
            throw err;
        })
        .finally(() => {
            if (queued.get(key) === task) {
                queued.delete(key);
            }
        });

    queued.set(key, task);
    return task;
}

export function playedDuration(track: Track, duration: number) {
    const trim = getTrim(track);
    return trim ? Math.max(0, Math.round(trim.end - trim.start)) : duration;
}
