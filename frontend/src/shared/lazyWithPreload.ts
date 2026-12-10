import { lazy } from "react";
import type { ComponentType } from "react";

export function lazyWithPreload<P extends object>(load: () => Promise<{ default: ComponentType<P> }>) {
    let promise: Promise<{ default: ComponentType<P> }> | null = null;
    const preload = () => {
        promise ??= load();
        return promise;
    };
    return Object.assign(lazy(preload), { preload });
}

export function preloadWhenIdle(preloads: (() => Promise<unknown>)[]) {
    const run = () => preloads.forEach((preload) => preload().catch(() => {}));
    if (typeof window.requestIdleCallback === "function") {
        const id = window.requestIdleCallback(run, { timeout: 3000 });
        return () => window.cancelIdleCallback(id);
    }
    const id = setTimeout(run, 1500);
    return () => clearTimeout(id);
}
