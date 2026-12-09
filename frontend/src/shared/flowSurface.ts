import { useEffect } from "react";
import { readAudioLevels } from "./player/audioLevels.ts";

const TEXTURE_SIZE = 320;
const PERIOD = 4;
const IDLE_COVER = 70;
const PLAYING_COVER = 56;
const LOUD_COVER = 34;

let texturePromise: Promise<string | null> | null = null;

function hashCell(x: number, y: number, period: number) {
    const ix = ((x % period) + period) % period;
    const iy = ((y % period) + period) % period;
    let h = ix * 374761393 + iy * 668265263;
    h = (h ^ (h >>> 13)) * 1274126177;
    return ((h ^ (h >>> 16)) >>> 0) / 4294967295;
}

function noise(x: number, y: number, period: number) {
    const ix = Math.floor(x);
    const iy = Math.floor(y);
    const fx = x - ix;
    const fy = y - iy;
    const ux = fx * fx * (3 - 2 * fx);
    const uy = fy * fy * (3 - 2 * fy);
    const a = hashCell(ix, iy, period);
    const b = hashCell(ix + 1, iy, period);
    const c = hashCell(ix, iy + 1, period);
    const d = hashCell(ix + 1, iy + 1, period);
    return a + (b - a) * ux + (c - a) * uy + (a - b - c + d) * ux * uy;
}

function fbm(x: number, y: number) {
    let value = 0;
    let amplitude = 0.5;
    let period = PERIOD;
    for (let i = 0; i < 3; i++) {
        value += amplitude * noise(x * (period / PERIOD), y * (period / PERIOD), period);
        amplitude *= 0.5;
        period *= 2;
    }
    return value / 0.875;
}

function renderTexture() {
    const canvas = document.createElement("canvas");
    canvas.width = TEXTURE_SIZE;
    canvas.height = TEXTURE_SIZE;
    const ctx = canvas.getContext("2d");
    if (!ctx) {
        return null;
    }
    const image = ctx.createImageData(TEXTURE_SIZE, TEXTURE_SIZE);
    const scale = PERIOD / TEXTURE_SIZE;
    for (let py = 0; py < TEXTURE_SIZE; py++) {
        for (let px = 0; px < TEXTURE_SIZE; px++) {
            const x = px * scale;
            const y = py * scale;
            const qx = fbm(x, y);
            const qy = fbm(x + 1.7, y + 2.3);
            const rx = fbm(x + 3 * qx + 0.4, y + 3 * qy + 1.1);
            const ry = fbm(x + 3 * qx + 2.6, y + 3 * qy + 0.3);
            const v = fbm(x + 3 * rx, y + 3 * ry);
            const band = 0.5 + 0.5 * Math.sin(v * 7 + qx * 3);
            const gray = Math.max(0, Math.min(255, Math.round((0.5 + (v - 0.5) * 0.9 + (band - 0.5) * 0.25) * 255)));
            const i = (py * TEXTURE_SIZE + px) * 4;
            image.data[i] = gray;
            image.data[i + 1] = gray;
            image.data[i + 2] = gray;
            image.data[i + 3] = 255;
        }
    }
    ctx.putImageData(image, 0, 0);
    return new Promise<string | null>((resolve) => {
        canvas.toBlob((blob) => resolve(blob ? URL.createObjectURL(blob) : null), "image/png");
    });
}

function loadFlowTexture() {
    texturePromise ??= new Promise<string | null>((resolve) => {
        const run = () => {
            const result = renderTexture();
            if (!result) {
                resolve(null);
                return;
            }
            result.then(resolve);
        };
        if (typeof window.requestIdleCallback === "function") {
            window.requestIdleCallback(run, { timeout: 2000 });
        } else {
            setTimeout(run, 300);
        }
    });
    return texturePromise;
}

export function useFlowSurface(enabled: boolean, isPlaying: boolean) {
    useEffect(() => {
        if (!enabled) {
            return;
        }
        const root = document.documentElement;
        let cancelled = false;
        loadFlowTexture().then((url) => {
            if (!cancelled && url) {
                root.style.setProperty("--flow-texture", `url("${url}")`);
            }
        });
        return () => {
            cancelled = true;
            root.style.removeProperty("--flow-texture");
        };
    }, [enabled]);

    useEffect(() => {
        if (!enabled) {
            return;
        }
        const root = document.documentElement;
        const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        const animate = isPlaying && !reduceMotion;
        root.style.setProperty("--flow-state", animate ? "running" : "paused");
        let cover = parseFloat(root.style.getPropertyValue("--flow-cover")) || IDLE_COVER;
        let lastWrite = 0;
        let lastFrame = 0;
        let frame = 0;

        const loop = (now: number) => {
            const dt = Math.min(0.1, lastFrame ? (now - lastFrame) / 1000 : 0);
            lastFrame = now;
            let target = IDLE_COVER;
            if (animate) {
                const levels = readAudioLevels();
                const energy = levels.live
                    ? Math.min(1, levels.bass * 0.9 + levels.mid * 0.6)
                    : 0.35 + 0.25 * Math.sin(now / 1000 * Math.PI * 0.5);
                target = PLAYING_COVER - (PLAYING_COVER - LOUD_COVER) * energy;
            }
            cover += (target - cover) * Math.min(1, dt * (target < cover ? 1.4 : 0.8));
            if (now - lastWrite > 100) {
                lastWrite = now;
                root.style.setProperty("--flow-cover", cover.toFixed(1) + "%");
            }
            if (animate || Math.abs(target - cover) > 0.3) {
                frame = requestAnimationFrame(loop);
            } else {
                root.style.setProperty("--flow-cover", target + "%");
            }
        };
        frame = requestAnimationFrame(loop);
        return () => cancelAnimationFrame(frame);
    }, [enabled, isPlaying]);

    useEffect(() => {
        if (enabled) {
            return;
        }
        const root = document.documentElement;
        for (const name of ["--flow-texture", "--flow-state", "--flow-cover"]) {
            root.style.removeProperty(name);
        }
    }, [enabled]);
}
