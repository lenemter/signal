import { useSyncExternalStore } from "react";

export type SyncedStore<T> = {
    get: () => T
    set: (next: T) => void
    notify: () => void
    subscribe: (listener: () => void) => () => void
    sync: (fetcher: (isStale: () => boolean) => Promise<T | void>) => Promise<void>
    hasSynced: () => boolean
    clear: () => void
}

export function useSyncedStore<T>(store: SyncedStore<T>): T {
    return useSyncExternalStore(store.subscribe, store.get);
}

export function useHasSynced<T>(store: SyncedStore<T>): boolean {
    return useSyncExternalStore(store.subscribe, store.hasSynced);
}

export function createSyncedStore<T>(createInitial: () => T): SyncedStore<T> {
    const listeners = new Set<() => void>();
    let value: T = createInitial();
    let runningSync: Promise<void> | null = null;
    let syncEpoch = 0;
    let synced = false;

    function notify() {
        listeners.forEach((listener) => listener());
    }

    return {
        get: () => value,
        set(next: T) {
            value = next;
            notify();
        },
        notify,
        subscribe(listener: () => void) {
            listeners.add(listener);
            return () => {
                listeners.delete(listener);
            };
        },
        sync(fetcher: (isStale: () => boolean) => Promise<T | void>): Promise<void> {
            if (!runningSync) {
                const epoch = syncEpoch;
                const isStale = () => epoch !== syncEpoch;
                runningSync = fetcher(isStale)
                    .then((next) => {
                        if (!isStale()) {
                            if (next !== undefined) {
                                value = next;
                            }
                            synced = true;
                            notify();
                        }
                    })
                    .catch(() => {
                        if (!isStale()) {
                            synced = true;
                            notify();
                        }
                    })
                    .finally(() => {
                        runningSync = null;
                    });
            }
            return runningSync;
        },
        hasSynced: () => synced,
        clear() {
            syncEpoch += 1;
            runningSync = null;
            synced = false;
            value = createInitial();
            notify();
        },
    };
}
