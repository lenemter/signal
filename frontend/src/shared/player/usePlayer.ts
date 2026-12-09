import { useEffect, useRef, useState } from "react";
import type { Track } from "../types.ts";
import { createEngine, prefetchSource, resolveSource } from "./source.ts";
import { getPlayerProgress, setPlayerProgress } from "./progressStore.ts";
import { startTrimFadeLoop } from "./trimFade.ts";
import { getTrim } from "./trims.ts";
import type { Trim } from "./trims.ts";
import type { EngineEvents, PlaybackSource, PlayerEngine } from "./types.ts";
import { findAlternatives } from "./alternatives.ts";
import { showToast } from "../toast.ts";
import { getServiceName } from "../music/services.ts";

export type RepeatMode = "off" | "one"

export type PlaybackEvent = {
    type: "start" | "complete" | "skip"
    track: Track
    listenedSeconds: number
}

const UPCOMING_COUNT = 3;
const AUTO_SKIP_DELAY = 6000;
const EARLY_END_SECONDS = 3;

function shuffleTracks(tracks: Track[]) {
    const result = [...tracks];
    for (let i = result.length - 1; i > 0; i--) {
        const j = Math.floor(Math.random() * (i + 1));
        [result[i], result[j]] = [result[j], result[i]];
    }
    return result;
}

const VOLUME_KEY = "signal-volume";

function loadVolume() {
    try {
        const text = localStorage.getItem(VOLUME_KEY);
        const value = Number(text);
        if (text !== null && value >= 0 && value <= 1) {
            return value;
        }
    } catch {
        return 0.7;
    }
    return 0.7;
}

function saveVolume(volume: number) {
    try {
        localStorage.setItem(VOLUME_KEY, String(volume));
    } catch {
        return;
    }
}

export function usePlayer(initialQueue: Track[], initialIndex = 0) {
    const [queue, setQueue] = useState(initialQueue);
    const [index, setIndex] = useState(initialIndex);
    const [isPlaying, setIsPlaying] = useState(false);
    const [isLoading, setIsLoading] = useState(false);
    const [volume, setVolumeState] = useState(loadVolume);

    useEffect(() => {
        setPlayerProgress(0, initialQueue[initialIndex]?.duration ?? 0);
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []);
    const [isShuffle, setIsShuffle] = useState(false);
    const [repeat, setRepeat] = useState<RepeatMode>("off");
    const [error, setError] = useState("");
    const [externalUrl, setExternalUrl] = useState<string | undefined>(undefined);
    const [autoSkipAt, setAutoSkipAt] = useState<number | null>(null);
    const autoSkipRef = useRef<() => void>(() => {});
    const heldSkipRef = useRef<number | null>(null);

    const engineRef = useRef<PlayerEngine | null>(null);
    const loadIdRef = useRef(0);
    const volumeRef = useRef(volume);
    const endedRef = useRef<() => void>(() => {});
    const pendingSeekRef = useRef<{ target: number, until: number } | null>(null);
    const extendRef = useRef<((count: number) => Track[]) | null>(null);
    const originalOrderRef = useRef<Track[]>(initialQueue);
    const trimPreviewRef = useRef<Trim | null | undefined>(undefined);
    const trimHoldRef = useRef(false);
    const onPlaybackEventRef = useRef<((event: PlaybackEvent) => void) | null>(null);

    function effectiveTrim(track: Track | undefined): Trim | null {
        return trimPreviewRef.current !== undefined ? trimPreviewRef.current : getTrim(track);
    }

    const lastTimeRef = useRef({ time: 0, stamp: 0, total: 0 });
    const fadeTimerRef = useRef<ReturnType<typeof setInterval> | undefined>(undefined);

    function seekEngine(seconds: number) {
        lastTimeRef.current = { ...lastTimeRef.current, time: seconds, stamp: performance.now() };
        pendingSeekRef.current = { target: seconds, until: Date.now() + 1500 };
        engineRef.current?.seek(seconds);
        setPlayerProgress(seconds);
    }

    function withUpcoming(list: Track[], trackIndex: number) {
        const extend = extendRef.current;
        const upcoming = list.length - trackIndex - 1;
        if (!extend || upcoming >= UPCOMING_COUNT) {
            return list;
        }
        return [...list, ...extend(UPCOMING_COUNT - upcoming)];
    }

    const currentTrack: Track | undefined = queue[index];

    async function startTrack(sourceList: Track[], trackIndex: number) {
        const list = withUpcoming(sourceList, trackIndex);
        const track = list[trackIndex];
        const loadId = loadIdRef.current + 1;
        loadIdRef.current = loadId;
        const isActual = () => loadIdRef.current === loadId;

        engineRef.current?.destroy();
        engineRef.current = null;

        setQueue(list);
        setIndex(trackIndex);
        setPlayerProgress(0, track.duration);
        setIsPlaying(false);
        setError("");
        setExternalUrl(undefined);
        setAutoSkipAt(null);
        heldSkipRef.current = null;
        setIsLoading(true);
        onPlaybackEventRef.current?.({ type: "start", track, listenedSeconds: 0 });

        let trimEndFired = false;
        let isEnginePlaying = false;

        clearInterval(fadeTimerRef.current);
        lastTimeRef.current = { time: 0, stamp: performance.now(), total: track.duration };
        fadeTimerRef.current = startTrimFadeLoop({
            isActive: isActual,
            getEngine: () => engineRef.current,
            getTrim: () => effectiveTrim(track),
            getBaseVolume: () => volumeRef.current,
            getPlaybackSnapshot: () => ({
                ...lastTimeRef.current,
                isPlaying: isEnginePlaying,
                isHeld: trimHoldRef.current,
            }),
        });

        let attempt = 0;
        let firstError: { message: string, externalUrl?: string } | null = null;
        let alternatives: Track[] | null = null;

        const giveUp = () => {
            const searched = alternatives !== null && track.service !== "local" && track.service !== undefined;
            setError((firstError?.message ?? "Не удалось включить трек").replace(/[.!\s]+$/, "") + (searched ? ". Замену на других платформах найти не удалось" : ""));
            setExternalUrl(firstError?.externalUrl ?? track.externalUrl);
            setIsPlaying(false);
            setIsLoading(false);
            setAutoSkipAt(Date.now() + AUTO_SKIP_DELAY);
        };

        const tryAlternative = async (message: string, externalUrl?: string) => {
            firstError ??= { message, externalUrl: externalUrl ?? track.externalUrl };
            engineRef.current?.destroy();
            engineRef.current = null;
            setIsLoading(true);
            if (alternatives === null) {
                try {
                    alternatives = await findAlternatives(track);
                } catch {
                    alternatives = [];
                }
                if (!isActual()) {
                    return;
                }
            }
            const alternative = alternatives.shift();
            if (alternative) {
                await attemptPlay(alternative);
            } else {
                giveUp();
            }
        };

        const attemptPlay = async (sourceTrack: Track, presetSource?: PlaybackSource) => {
            attempt += 1;
            let fallbackSource: PlaybackSource | undefined;
            const attemptId = attempt;
            const isLive = () => isActual() && attempt === attemptId;
            const isAlternative = sourceTrack !== track;
            let hasStarted = false;

            const events: EngineEvents = {
                onTime: (time, total) => {
                    if (isLive()) {
                        const pending = pendingSeekRef.current;
                        if (pending && Date.now() < pending.until && Math.abs(time - pending.target) > 1) {
                            return;
                        }
                        pendingSeekRef.current = null;
                        lastTimeRef.current = { time, stamp: performance.now(), total: total > 0 ? total : lastTimeRef.current.total };
                        setPlayerProgress(time, total > 0 ? total : undefined);
                        const trim = effectiveTrim(track);
                        if (!trim || trimHoldRef.current) {
                            trimEndFired = false;
                        } else if (time >= trim.end) {
                            if (!trimEndFired) {
                                trimEndFired = true;
                                if (trimPreviewRef.current !== undefined) {
                                    seekEngine(trim.start);
                                } else {
                                    engineRef.current?.pause();
                                    seekEngine(trim.start);
                                    endedRef.current();
                                }
                            }
                        } else if (time < trim.start - 0.5) {
                            seekEngine(trim.start);
                        } else {
                            trimEndFired = false;
                        }
                    }
                },
                onPlayingChange: (playing) => {
                    if (isLive()) {
                        isEnginePlaying = playing;
                        lastTimeRef.current = { ...lastTimeRef.current, stamp: performance.now() };
                        setIsPlaying(playing);
                        setIsLoading(false);
                        if (playing && !hasStarted) {
                            hasStarted = true;
                            if (isAlternative) {
                                const from = getServiceName(sourceTrack.service ?? "");
                                showToast(sourceTrack.service === track.service
                                    ? `«${track.title}» недоступен по старой ссылке — играет другая загрузка из ${from}`
                                    : `«${track.title}» не открылся в ${getServiceName(track.service ?? "")} — играет из ${from}`);
                            }
                        }
                    }
                },
                onEnded: () => {
                    if (!isLive()) {
                        return;
                    }
                    const startAt = isAlternative ? 0 : effectiveTrim(track)?.start ?? 0;
                    const played = lastTimeRef.current.time - startAt;
                    const isLong = sourceTrack.duration === 0 || sourceTrack.duration > EARLY_END_SECONDS * 3;
                    if (isLong && (!hasStarted || played < EARLY_END_SECONDS)) {
                        events.onError(`${getServiceName(sourceTrack.service ?? "")} остановил трек сразу после запуска — похоже, он недоступен`);
                        return;
                    }
                    endedRef.current();
                },
                onError: (message) => {
                    if (!isLive()) {
                        return;
                    }
                    if (hasStarted) {
                        firstError = { message, externalUrl: sourceTrack.externalUrl };
                        giveUp();
                    } else if (fallbackSource) {
                        firstError ??= { message, externalUrl: sourceTrack.externalUrl };
                        engineRef.current?.destroy();
                        engineRef.current = null;
                        void attemptPlay(sourceTrack, fallbackSource);
                    } else {
                        void tryAlternative(message, sourceTrack.externalUrl);
                    }
                },
            };

            try {
                const source = presetSource ?? await resolveSource(sourceTrack);
                if (!isLive()) {
                    return;
                }

                if (source.kind === "unsupported") {
                    await tryAlternative(source.message, source.externalUrl);
                    return;
                }

                fallbackSource = source.fallback;
                const engine = createEngine(source.kind, events);
                engineRef.current = engine;
                engine.setVolume(volumeRef.current);
                await engine.load(source.src);
                if (!isLive()) {
                    return;
                }

                const trim = isAlternative ? null : effectiveTrim(track);
                if (trim && trim.start > 0) {
                    pendingSeekRef.current = { target: trim.start, until: Date.now() + 1500 };
                    lastTimeRef.current = { ...lastTimeRef.current, time: trim.start, stamp: performance.now() };
                    engine.seek(trim.start);
                    setPlayerProgress(trim.start);
                    engine.setVolume(0);
                }
                engine.play();
            } catch (err) {
                if (isLive()) {
                    await tryAlternative(err instanceof Error ? err.message : "Не удалось включить трек");
                }
            }
        };

        await attemptPlay(track);
    }

    function getNextIndex() {
        if (queue.length === 0) {
            return null;
        }
        if (index + 1 < queue.length) {
            return index + 1;
        }
        return null;
    }

    function playTrack(track: Track, list: Track[], extend?: (count: number) => Track[]) {
        const isSameSource = currentTrack && track.service === currentTrack.service && track.serviceId === currentTrack.serviceId;
        if (!extend && currentTrack && track.id === currentTrack.id && isSameSource && engineRef.current) {
            togglePlay();
            return;
        }

        extendRef.current = extend ?? null;
        const foundIndex = list.findIndex((item) => item.id === track.id);
        if (foundIndex !== -1 && list[foundIndex] !== track) {
            list = list.map((item, i) => (i === foundIndex ? track : item));
        }
        originalOrderRef.current = list;
        const trackIndex = foundIndex;
        if (trackIndex === -1) {
            startTrack([track], 0);
        } else if (isShuffle && !extend) {
            startTrack([track, ...shuffleTracks(list.filter((_, i) => i !== trackIndex))], 0);
        } else {
            startTrack(list, trackIndex);
        }
    }

    function cancelAutoSkip() {
        heldSkipRef.current = null;
        setAutoSkipAt(null);
    }

    function holdAutoSkip(isHeld: boolean) {
        if (isHeld) {
            if (autoSkipAt !== null) {
                heldSkipRef.current = Math.max(1000, autoSkipAt - Date.now());
                setAutoSkipAt(null);
            }
        } else if (heldSkipRef.current !== null) {
            setAutoSkipAt(Date.now() + heldSkipRef.current);
            heldSkipRef.current = null;
        }
    }

    function togglePlay() {
        cancelAutoSkip();
        const engine = engineRef.current;
        if (engine === null) {
            if (!isLoading && currentTrack) {
                startTrack(queue, index);
            }
            return;
        }
        if (isPlaying) {
            engine.pause();
        } else {
            engine.play();
        }
    }

    function seek(seconds: number) {
        cancelAutoSkip();
        const trim = effectiveTrim(currentTrack);
        const target = trim ? Math.min(Math.max(seconds, trim.start), Math.max(trim.start, trim.end - 0.5)) : seconds;
        seekEngine(target);
    }

    function setTrimPreview(trim: Trim | null | undefined) {
        trimPreviewRef.current = trim;
    }

    function setTrimHold(isHeld: boolean) {
        trimHoldRef.current = isHeld;
    }

    function next() {
        if (currentTrack) {
            const listened = lastTimeRef.current.time;
            const skipThreshold = Math.min(20, Math.max(5, (currentTrack.duration || 60) * 0.5));
            if (listened < skipThreshold) {
                onPlaybackEventRef.current?.({ type: "skip", track: currentTrack, listenedSeconds: listened });
            }
        }
        const nextIndex = getNextIndex();
        if (nextIndex !== null) {
            startTrack(queue, nextIndex);
        }
    }

    function trackStart() {
        return effectiveTrim(currentTrack)?.start ?? 0;
    }

    function prev() {
        if (getPlayerProgress().currentTime > trackStart() + 3 || queue.length < 2) {
            seek(trackStart());
        } else if (index > 0) {
            startTrack(queue, index - 1);
        } else {
            seek(trackStart());
        }
    }

    function handleEnded() {
        if (currentTrack) {
            onPlaybackEventRef.current?.({
                type: "complete",
                track: currentTrack,
                listenedSeconds: lastTimeRef.current.time || currentTrack.duration || 0,
            });
        }
        if (repeat === "one") {
            seek(trackStart());
            engineRef.current?.play();
            return;
        }
        const nextIndex = getNextIndex();
        if (nextIndex === null) {
            setIsPlaying(false);
            return;
        }
        startTrack(queue, nextIndex);
    }

    function playAt(trackIndex: number) {
        if (trackIndex === index && engineRef.current) {
            togglePlay();
            return;
        }
        if (queue[trackIndex]) {
            startTrack(queue, trackIndex);
        }
    }

    function removeAt(trackIndex: number) {
        if (trackIndex === index || !queue[trackIndex]) {
            return;
        }
        const newIndex = trackIndex < index ? index - 1 : index;
        setQueue(withUpcoming(queue.filter((_, i) => i !== trackIndex), newIndex));
        setIndex(newIndex);
    }

    function setExtend(extend: ((count: number) => Track[]) | null) {
        extendRef.current = extend;
        if (extend) {
            setQueue(withUpcoming(queue, index));
        }
    }

    function setOnPlaybackEvent(handler: ((event: PlaybackEvent) => void) | null) {
        onPlaybackEventRef.current = handler;
    }

    function clearUpcoming() {
        setQueue(withUpcoming(queue.slice(0, index + 1), index));
    }

    function setVolume(newVolume: number) {
        volumeRef.current = newVolume;
        setVolumeState(newVolume);
        engineRef.current?.setVolume(newVolume);
        saveVolume(newVolume);
    }

    function toggleShuffle() {
        const played = queue.slice(0, index + 1);
        const upcoming = queue.slice(index + 1);
        if (!isShuffle) {
            originalOrderRef.current = queue;
            setQueue([...played, ...shuffleTracks(upcoming)]);
        } else {
            const original = originalOrderRef.current;
            const ordered = original.filter((track) => upcoming.includes(track));
            const extra = upcoming.filter((track) => !original.includes(track));
            setQueue([...played, ...ordered, ...extra]);
        }
        setIsShuffle(!isShuffle);
    }

    function cycleRepeat() {
        setRepeat(repeat === "off" ? "one" : "off");
    }

    function stop() {
        setAutoSkipAt(null);
        loadIdRef.current += 1;
        engineRef.current?.destroy();
        engineRef.current = null;
        setIsPlaying(false);
        setIsLoading(false);
        setPlayerProgress(0);
        if ("mediaSession" in navigator) {
            navigator.mediaSession.metadata = null;
        }
    }

    function reset(initialQueue: Track[]) {
        stop();
        extendRef.current = null;
        setQueue(initialQueue);
        setIndex(0);
        setError("");
        setExternalUrl(undefined);
    }

    useEffect(() => {
        endedRef.current = handleEnded;
        autoSkipRef.current = () => {
            const target = getNextIndex();
            if (target !== null) {
                startTrack(queue, target);
            }
        };

        if ("mediaSession" in navigator) {
            navigator.mediaSession.setActionHandler("play", togglePlay);
            navigator.mediaSession.setActionHandler("pause", togglePlay);
            navigator.mediaSession.setActionHandler("nexttrack", next);
            navigator.mediaSession.setActionHandler("previoustrack", prev);
        }
    });

    useEffect(() => {
        if (!("mediaSession" in navigator) || !currentTrack) {
            return;
        }
        navigator.mediaSession.metadata = new MediaMetadata({
            title: currentTrack.title,
            artist: currentTrack.artist,
            artwork: [{ src: currentTrack.cover }],
        });
    }, [currentTrack]);

    useEffect(() => {
        if ("mediaSession" in navigator) {
            navigator.mediaSession.playbackState = isPlaying ? "playing" : "paused";
        }
    }, [isPlaying]);

    const nextIndex = getNextIndex();
    const nextTrack = nextIndex !== null ? queue[nextIndex] : undefined;
    useEffect(() => {
        if (!isPlaying || !nextTrack) {
            return;
        }
        const timer = setTimeout(() => prefetchSource(nextTrack), 2000);
        return () => clearTimeout(timer);
    }, [isPlaying, nextTrack]);

    useEffect(() => {
        if (autoSkipAt === null) {
            return;
        }
        const timer = setTimeout(() => {
            setAutoSkipAt(null);
            autoSkipRef.current();
        }, Math.max(0, autoSkipAt - Date.now()));
        return () => clearTimeout(timer);
    }, [autoSkipAt]);

    useEffect(() => {
        return () => {
            clearInterval(fadeTimerRef.current);
            engineRef.current?.destroy();
        };
    }, []);

    return {
        currentTrack,
        isPlaying,
        isLoading,
        volume,
        isShuffle,
        repeat,
        error,
        externalUrl,
        autoSkipAt: nextIndex !== null ? autoSkipAt : null,
        cancelAutoSkip,
        holdAutoSkip,
        hasNext: getNextIndex() !== null,
        queue,
        index,
        isEndless: extendRef.current !== null,
        setExtend,
        setOnPlaybackEvent,
        setTrimPreview,
        setTrimHold,
        playAt,
        removeAt,
        clearUpcoming,
        playTrack,
        togglePlay,
        seek,
        next,
        prev,
        setVolume,
        toggleShuffle,
        cycleRepeat,
        stop,
        reset,
    };
}

export type PlayerControls = ReturnType<typeof usePlayer>
