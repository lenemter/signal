import { useEffect, useState } from "react";
import { setWaveOverride, useWaveMood, useWaveOverride, WAVE_PALETTES, WAVE_STYLE_NAMES, WAVE_STYLES, WAVE_TIMES } from "../shared/waveTheme.ts";
import type { WaveStyle, WaveTime } from "../shared/waveTheme.ts";

const TIMES = Object.keys(WAVE_TIMES) as WaveTime[];
const COMBOS = WAVE_STYLES.flatMap((style) => TIMES.map((time) => ({ style, time })));
const CYCLE_INTERVAL = 4000;

function isThemeDebugEnabled() {
    if (import.meta.env.DEV) {
        return true;
    }
    try {
        return localStorage.getItem("signal-debug") === "1";
    } catch {
        return false;
    }
}

const IS_ENABLED = isThemeDebugEnabled();

function ThemeDebug() {
    const [isOpen, setIsOpen] = useState(false);
    const [isCycling, setIsCycling] = useState(false);
    const override = useWaveOverride();
    const { style, time } = useWaveMood();

    useEffect(() => {
        if (!IS_ENABLED) {
            return;
        }
        const onKeyDown = (event: KeyboardEvent) => {
            if (event.altKey && event.shiftKey && !event.ctrlKey && !event.metaKey && event.code === "KeyP") {
                event.preventDefault();
                setIsOpen((value) => !value);
            } else if (event.key === "Escape") {
                setIsOpen(false);
            }
        };
        window.addEventListener("keydown", onKeyDown);
        return () => window.removeEventListener("keydown", onKeyDown);
    }, []);

    useEffect(() => {
        if (!isCycling) {
            return;
        }
        const id = setInterval(() => {
            const index = COMBOS.findIndex((combo) => combo.style === style && combo.time === time);
            setWaveOverride(COMBOS[(index + 1) % COMBOS.length]);
        }, CYCLE_INTERVAL);
        return () => clearInterval(id);
    }, [isCycling, style, time]);

    const step = (delta: number) => {
        setIsCycling(false);
        const index = COMBOS.findIndex((combo) => combo.style === style && combo.time === time);
        setWaveOverride(COMBOS[(index + delta + COMBOS.length) % COMBOS.length]);
    };

    const pick = (next: { style?: WaveStyle, time?: WaveTime }) => {
        setIsCycling(false);
        setWaveOverride({ ...override, ...next });
    };

    const isAuto = !override.style && !override.time;

    if (!IS_ENABLED || !isOpen) {
        return null;
    }

    return (
        <div className="theme-debug">
            <div className="theme-debug-panel">
                <div className="theme-debug-head">
                    <span>{WAVE_STYLE_NAMES[style]} · {WAVE_TIMES[time].name}</span>
                    <span className="theme-debug-count">
                        {COMBOS.findIndex((combo) => combo.style === style && combo.time === time) + 1}/{COMBOS.length}
                        <button type="button" className="theme-debug-close" onClick={() => setIsOpen(false)} aria-label="Закрыть" title="Закрыть · Esc">×</button>
                    </span>
                </div>
                <div className="theme-debug-grid">
                    <span/>
                    {TIMES.map((t) => (
                        <button
                            key={t}
                            type="button"
                            className={override.time === t ? "theme-debug-axis active" : "theme-debug-axis"}
                            onClick={() => pick({ time: override.time === t ? undefined : t })}
                        >
                            {WAVE_TIMES[t].name}
                        </button>
                    ))}
                    {WAVE_STYLES.map((s) => (
                        <div key={s} className="theme-debug-row">
                            <button
                                type="button"
                                className={override.style === s ? "theme-debug-axis active" : "theme-debug-axis"}
                                onClick={() => pick({ style: override.style === s ? undefined : s })}
                            >
                                {WAVE_STYLE_NAMES[s]}
                            </button>
                            {TIMES.map((t) => {
                                const palette = WAVE_PALETTES[s][t];
                                const isCurrent = s === style && t === time;
                                return (
                                    <button
                                        key={t}
                                        type="button"
                                        className={isCurrent ? "theme-debug-swatch current" : "theme-debug-swatch"}
                                        style={{ background: `linear-gradient(135deg, ${palette.bg} 0 45%, ${palette.acc} 45% 75%, ${palette.acc2} 75%)` }}
                                        title={`${WAVE_STYLE_NAMES[s]} · ${WAVE_TIMES[t].name}`}
                                        aria-label={`${WAVE_STYLE_NAMES[s]} · ${WAVE_TIMES[t].name}`}
                                        onClick={() => pick({ style: s, time: t })}
                                    />
                                );
                            })}
                        </div>
                    ))}
                </div>
                <div className="theme-debug-actions">
                    <button type="button" onClick={() => step(-1)} aria-label="Предыдущая">←</button>
                    <button type="button" className={isCycling ? "active" : ""} onClick={() => setIsCycling((value) => !value)}>
                        {isCycling ? "Стоп" : "Перебор"}
                    </button>
                    <button type="button" onClick={() => step(1)} aria-label="Следующая">→</button>
                    <button
                        type="button"
                        className={isAuto ? "active" : ""}
                        onClick={() => {
                            setIsCycling(false);
                            setWaveOverride({});
                        }}
                    >
                        Авто
                    </button>
                </div>
            </div>
        </div>
    );
}

export default ThemeDebug
