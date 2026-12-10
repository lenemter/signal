import { useEffect, useLayoutEffect, useState, useSyncExternalStore } from "react";

export type WaveStyle = "grid" | "blue" | "glitch" | "spec" | "scope";
export type WaveTime = "morning" | "day" | "evening" | "night";

type Palette = {
    bg: string
    ink: string
    sub: string
    line: string
    acc: string
    acc2: string
    sun: string
    cloud?: string
    b1?: string
    b2?: string
    b3?: string
    b4?: string
}

export const WAVE_STYLES: WaveStyle[] = ["grid", "blue", "glitch", "spec", "scope"];

export const WAVE_STYLE_NAMES: Record<WaveStyle, string> = {
    grid: "Сетка",
    blue: "Чертёж",
    glitch: "Вспышка",
    spec: "Спектр",
    scope: "Пульт",
};

export const WAVE_TIMES: Record<WaveTime, { name: string, title: string, starOpacity: number }> = {
    morning: { name: "Утро", title: "Эфир на рассвете", starOpacity: 0.2 },
    day: { name: "День", title: "Эфир в зените", starOpacity: 0.12 },
    evening: { name: "Вечер", title: "Эфир на закате", starOpacity: 0.45 },
    night: { name: "Ночь", title: "Ночной эфир", starOpacity: 1 },
};

export const WAVE_PALETTES: Record<WaveStyle, Record<WaveTime, Palette>> = {
    grid: {
        morning: { bg: "#2B2440", ink: "#FFF3E8", sub: "#E6CFC7", line: "#FFD9C2", acc: "#FF9E7A", acc2: "#FFD9C2", cloud: "#FFE3D6", sun: "#FFC9A0" },
        day: { bg: "#0E2A52", ink: "#FFFFFF", sub: "#CFE4FA", line: "#D6ECFF", acc: "#8FD0FF", acc2: "#FFD60A", cloud: "#FFFFFF", sun: "#FFF2B0" },
        evening: { bg: "#1A0F2A", ink: "#FFEDE3", sub: "#E6C3B4", line: "#FFC7A8", acc: "#FF5A36", acc2: "#F2B51C", cloud: "#FFB89A", sun: "#F2B51C" },
        night: { bg: "#06070B", ink: "#F4F6FF", sub: "#C9D6FF", line: "#C9D6FF", acc: "#7C86FF", acc2: "#7FE0D0", cloud: "#BFC8E6", sun: "#F3EBC6" },
    },
    blue: {
        morning: { bg: "#1F2A33", ink: "#F4ECE0", sub: "#CFC6B8", line: "#E6DCCB", acc: "#FFB38A", acc2: "#FFE3A1", sun: "#FFC9A0" },
        day: { bg: "#14231F", ink: "#E9F0E6", sub: "#BFD3C6", line: "#D8E6DC", acc: "#D7E23A", acc2: "#F2A23A", sun: "#FFF2B0" },
        evening: { bg: "#2A1C14", ink: "#FBEBD8", sub: "#DCC3A8", line: "#E8D2B8", acc: "#F2B51C", acc2: "#F0582F", sun: "#F2B51C" },
        night: { bg: "#0D1226", ink: "#E6ECFF", sub: "#B4C0E6", line: "#B4C0E6", acc: "#8FA8FF", acc2: "#7FE0D0", sun: "#F3EBC6" },
    },
    glitch: {
        morning: { bg: "#1D2430", ink: "#FFE3B0", sub: "#F4E6CC", line: "#FFE3B0", acc: "#FFE3B0", acc2: "#FF9E7A", sun: "#FFC9A0" },
        day: { bg: "#122024", ink: "#6FE6BC", sub: "#D6F5E8", line: "#6FE6BC", acc: "#6FE6BC", acc2: "#F0502A", sun: "#FFF2B0" },
        evening: { bg: "#241420", ink: "#FF9A7A", sub: "#F7D9CE", line: "#FF9A7A", acc: "#FF7A59", acc2: "#C98A12", sun: "#F2B51C" },
        night: { bg: "#0A0F1E", ink: "#8FD8E8", sub: "#CDEAF2", line: "#8FD8E8", acc: "#8FD8E8", acc2: "#5B4BD6", sun: "#F3EBC6" },
    },
    spec: {
        morning: { bg: "#141826", ink: "#FFFFFF", sub: "#D6DAE8", line: "#FFFFFF", acc: "#FFE3A1", acc2: "#FFB3A1", b1: "#FFB3A1", b2: "#FFE3A1", b3: "#BFE8C8", b4: "#A9D0FF", sun: "#FFE3C2" },
        day: { bg: "#04050A", ink: "#FFFFFF", sub: "#C7CCDA", line: "#FFFFFF", acc: "#FFFFFF", acc2: "#FFD60A", b1: "#FF3B30", b2: "#FFD60A", b3: "#30D158", b4: "#3A8DFF", sun: "#FFFFFF" },
        evening: { bg: "#0C0508", ink: "#FFF1E6", sub: "#E0C6BC", line: "#FFE0CC", acc: "#FFB52A", acc2: "#FF3B30", b1: "#FF3B30", b2: "#FFB52A", b3: "#FF7A2A", b4: "#C2408F", sun: "#F2B51C" },
        night: { bg: "#03040C", ink: "#EEF0FF", sub: "#B9BEDC", line: "#EEF0FF", acc: "#B58CFF", acc2: "#7FE0D0", b1: "#5B4BD6", b2: "#B58CFF", b3: "#7FE0D0", b4: "#3A8DFF", sun: "#F3EBC6" },
    },
    scope: {
        morning: { bg: "#1C2230", ink: "#FFF0E6", sub: "#D8CFCC", line: "#FFE3D0", acc: "#FFA98A", acc2: "#9FC8F0", b1: "#9FC8F0", b2: "#FFA98A", b3: "#FF6F61", b4: "#FFE3A1", sun: "#FFC9A0" },
        day: { bg: "#0F2238", ink: "#FFFFFF", sub: "#CFE0F2", line: "#D6ECFF", acc: "#7FD4FF", acc2: "#FFD24A", b1: "#7FD4FF", b2: "#FFD24A", b3: "#FF5A4A", b4: "#FFFFFF", sun: "#FFF2B0" },
        evening: { bg: "#1E1222", ink: "#FFEDE3", sub: "#E6C3B4", line: "#FFC7A8", acc: "#FF6A3D", acc2: "#F2B51C", b1: "#FFC7A8", b2: "#FF6A3D", b3: "#FF3B30", b4: "#F2B51C", sun: "#F2B51C" },
        night: { bg: "#070A14", ink: "#EEF0FF", sub: "#B9BEDC", line: "#C9D6FF", acc: "#8FA8FF", acc2: "#7FE0D0", b1: "#8FA8FF", b2: "#7FE0D0", b3: "#FF6B8A", b4: "#F3EBC6", sun: "#F3EBC6" },
    },
};

export function getWaveTime(hour: number): WaveTime {
    if (hour >= 6 && hour < 12) {
        return "morning";
    }
    if (hour >= 12 && hour < 18) {
        return "day";
    }
    if (hour >= 18 && hour < 23) {
        return "evening";
    }
    return "night";
}

const LAST_STYLE_KEY = "signal-wave-style";
let sessionStyle: WaveStyle | null = null;

export function getSessionWaveStyle(): WaveStyle {
    if (sessionStyle) {
        return sessionStyle;
    }
    let last: string | null = null;
    try {
        last = localStorage.getItem(LAST_STYLE_KEY);
    } catch {
        last = null;
    }
    const choices = WAVE_STYLES.filter((style) => style !== last);
    sessionStyle = choices[Math.floor(Math.random() * choices.length)];
    try {
        localStorage.setItem(LAST_STYLE_KEY, sessionStyle);
    } catch {
        // ignore storage errors
    }
    return sessionStyle;
}

export function waveCssVariables(style: WaveStyle, time: WaveTime) {
    const palette = WAVE_PALETTES[style][time];
    const variables: Record<string, string> = {
        "--wave-bg": palette.bg,
        "--wave-ink": palette.ink,
        "--wave-sub": palette.sub,
        "--wave-line": palette.line,
        "--wave-acc": palette.acc,
        "--wave-acc2": palette.acc2,
        "--wave-sun": palette.sun,
    };
    return variables;
}

function hexToRgb(hex: string): [number, number, number] {
    const value = parseInt(hex.slice(1), 16);
    return [(value >> 16) & 255, (value >> 8) & 255, value & 255];
}

function rgbToHsl([r, g, b]: [number, number, number]): [number, number, number] {
    const rn = r / 255;
    const gn = g / 255;
    const bn = b / 255;
    const max = Math.max(rn, gn, bn);
    const min = Math.min(rn, gn, bn);
    const l = (max + min) / 2;
    if (max === min) {
        return [0, 0, l];
    }
    const d = max - min;
    const s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
    let h: number;
    if (max === rn) {
        h = (gn - bn) / d + (gn < bn ? 6 : 0);
    } else if (max === gn) {
        h = (bn - rn) / d + 2;
    } else {
        h = (rn - gn) / d + 4;
    }
    return [h * 60, s, l];
}

function hslToHex(h: number, s: number, l: number) {
    const k = (n: number) => (n + h / 30) % 12;
    const a = s * Math.min(l, 1 - l);
    const channel = (n: number) => Math.round((l - a * Math.max(-1, Math.min(k(n) - 3, Math.min(9 - k(n), 1)))) * 255);
    return "#" + [channel(0), channel(8), channel(4)].map((v) => v.toString(16).padStart(2, "0")).join("").toUpperCase();
}

function mixHex(a: string, b: string, amount: number) {
    const ca = hexToRgb(a);
    const cb = hexToRgb(b);
    return "#" + ca.map((v, i) => Math.round(v + (cb[i] - v) * amount).toString(16).padStart(2, "0")).join("").toUpperCase();
}

export function siteThemeVariables(style: WaveStyle, time: WaveTime) {
    const palette = WAVE_PALETTES[style][time];
    const [hue, saturation] = rgbToHsl(hexToRgb(palette.bg));
    const tint = Math.min(0.55, saturation * 0.85);
    const surface = (lightness: number, factor = 1) => hslToHex(hue, tint * factor, lightness);
    return {
        "--black": surface(0.065),
        "--dark": surface(0.1, 0.85),
        "--row": surface(0.12, 0.8),
        "--hover": surface(0.145, 0.75),
        "--border": surface(0.18, 0.6),
        "--input-border": surface(0.22, 0.55),
        "--accent": palette.acc,
        "--orange": palette.acc2,
        "--text": mixHex(palette.sub, "#FFFFFF", 0.4),
        "--light-gray": palette.sub,
        "--gray": mixHex(palette.sub, palette.bg, 0.38),
    };
}

export type WaveOverride = {
    style?: WaveStyle
    time?: WaveTime
}

const OVERRIDE_KEY = "signal-wave-override";
const overrideListeners = new Set<() => void>();

function readStoredOverride(): WaveOverride {
    try {
        const value = JSON.parse(localStorage.getItem(OVERRIDE_KEY) ?? "{}");
        return {
            style: WAVE_STYLES.includes(value?.style) ? value.style : undefined,
            time: value?.time in WAVE_TIMES ? value.time : undefined,
        };
    } catch {
        return {};
    }
}

let waveOverride: WaveOverride = readStoredOverride();

export function getWaveOverride() {
    return waveOverride;
}

export function setWaveOverride(next: WaveOverride) {
    waveOverride = { style: next.style, time: next.time };
    try {
        if (waveOverride.style || waveOverride.time) {
            localStorage.setItem(OVERRIDE_KEY, JSON.stringify(waveOverride));
        } else {
            localStorage.removeItem(OVERRIDE_KEY);
        }
    } catch {
        // ignore storage errors
    }
    overrideListeners.forEach((listener) => listener());
}

function subscribeOverride(listener: () => void) {
    overrideListeners.add(listener);
    return () => {
        overrideListeners.delete(listener);
    };
}

export function useWaveOverride() {
    return useSyncExternalStore(subscribeOverride, getWaveOverride);
}

export function useWaveMood() {
    const [sessionStyle] = useState(getSessionWaveStyle);
    const [now, setNow] = useState(() => new Date());
    const override = useWaveOverride();
    useEffect(() => {
        const id = setInterval(() => setNow(new Date()), 60_000);
        return () => clearInterval(id);
    }, []);
    return {
        style: override.style ?? sessionStyle,
        time: override.time ?? getWaveTime(now.getHours()),
        now,
    };
}

const DEFAULT_THEME_COLOR = "#12130F";

export function applySiteTheme(style: WaveStyle, time: WaveTime) {
    const root = document.documentElement;
    const variables = siteThemeVariables(style, time);
    for (const [name, value] of Object.entries(variables)) {
        root.style.setProperty(name, value);
    }
    document.querySelector('meta[name="theme-color"]')?.setAttribute("content", variables["--black"]);
}

export function clearSiteTheme() {
    const root = document.documentElement;
    for (const name of Object.keys(siteThemeVariables("grid", "day"))) {
        root.style.removeProperty(name);
    }
    document.querySelector('meta[name="theme-color"]')?.setAttribute("content", DEFAULT_THEME_COLOR);
}

export function applyInitialSiteTheme() {
    applySiteTheme(waveOverride.style ?? getSessionWaveStyle(), waveOverride.time ?? getWaveTime(new Date().getHours()));
}

export function useSiteWaveTheme(enabled: boolean) {
    const { style, time } = useWaveMood();
    useLayoutEffect(() => {
        if (enabled) {
            applySiteTheme(style, time);
        } else {
            clearSiteTheme();
        }
    }, [style, time, enabled]);
}
