import { describe, expect, it, vi } from "vitest";
import { createSyncedStore } from "./syncedStore.ts";

describe("createSyncedStore", () => {
    it("gets, sets, notifies subscribers, and stops after unsubscribe", () => {
        const store = createSyncedStore(() => 0);
        const listener = vi.fn();
        const unsubscribe = store.subscribe(listener);

        expect(store.get()).toBe(0);
        expect(store.hasSynced()).toBe(false);

        store.set(5);
        expect(store.get()).toBe(5);
        expect(listener).toHaveBeenCalledTimes(1);

        unsubscribe();
        store.set(6);
        expect(listener).toHaveBeenCalledTimes(1);
    });

    it("deduplicates concurrent sync calls and marks synced on success", async () => {
        const store = createSyncedStore<string[]>(() => []);
        let resolveFetch!: (val: string[]) => void;
        const fetcher = vi.fn(() => new Promise<string[]>((resolve) => {
            resolveFetch = resolve;
        }));

        const p1 = store.sync(fetcher);
        const p2 = store.sync(fetcher);
        expect(fetcher).toHaveBeenCalledTimes(1);

        resolveFetch(["a", "b"]);
        await Promise.all([p1, p2]);
        expect(store.get()).toEqual(["a", "b"]);
        expect(store.hasSynced()).toBe(true);
    });

    it("ignores stale sync result after clear()", async () => {
        const store = createSyncedStore(() => "initial");
        let resolveFetch!: (val: string) => void;
        const staleFlags: boolean[] = [];

        const syncPromise = store.sync(async (isStale) => {
            const val = await new Promise<string>((resolve) => {
                resolveFetch = resolve;
            });
            staleFlags.push(isStale());
            return val;
        });

        store.clear();
        expect(store.get()).toBe("initial");
        expect(store.hasSynced()).toBe(false);

        resolveFetch("stale-value");
        await syncPromise;
        expect(staleFlags).toEqual([true]);
        expect(store.get()).toBe("initial");
        expect(store.hasSynced()).toBe(false);
    });

    it("marks store synced and notifies even when fetcher throws", async () => {
        const store = createSyncedStore(() => 10);
        const listener = vi.fn();
        store.subscribe(listener);

        await store.sync(async () => {
            throw new Error("network");
        });

        expect(store.get()).toBe(10);
        expect(store.hasSynced()).toBe(true);
        expect(listener).toHaveBeenCalledTimes(1);
    });
});
