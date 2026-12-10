import type { EngineEvents, PlayerEngine } from "./types.ts";
import { describeAudioError } from "./audioError.ts";
import { isAnalysedAudio, isSameOriginAudio, releaseAudioElement, trackAudioElement } from "./audioLevels.ts";

const LOAD_TIMEOUT = 12000;

export function createAudioEngine(events: EngineEvents): PlayerEngine {
    let isDestroyed = false;
    let volume = 1;
    let loadTimer: ReturnType<typeof setTimeout> | undefined;

    function clearLoadTimer() {
        clearTimeout(loadTimer);
        loadTimer = undefined;
    }

    function createElement() {
        const element = new Audio();
        element.preload = "auto";
        element.volume = volume;
        const sendTime = () => {
            if (!isDestroyed && element === audio) {
                events.onTime(element.currentTime, Number.isFinite(element.duration) ? element.duration : 0);
            }
        };
        element.addEventListener("timeupdate", sendTime);
        element.addEventListener("durationchange", sendTime);
        element.addEventListener("playing", () => !isDestroyed && element === audio && events.onPlayingChange(true));
        element.addEventListener("loadeddata", () => element === audio && clearLoadTimer());
        element.addEventListener("pause", () => !isDestroyed && element === audio && events.onPlayingChange(false));
        element.addEventListener("ended", () => !isDestroyed && element === audio && events.onEnded());
        element.addEventListener("error", () => {
            if (isDestroyed || element !== audio || !element.getAttribute("src")) {
                return;
            }
            clearLoadTimer();
            const src = element.src;
            describeAudioError(element, src).then((message) => {
                if (!isDestroyed && element === audio && element.src === src) {
                    events.onError(message);
                }
            });
        });
        return element;
    }

    function dispose(element: HTMLAudioElement) {
        releaseAudioElement(element);
        element.pause();
        element.removeAttribute("src");
        element.load();
    }

    let audio: HTMLAudioElement = createElement();

    return {
        async load(src) {
            if (isAnalysedAudio(audio) && !isSameOriginAudio(src)) {
                const previous = audio;
                audio = createElement();
                dispose(previous);
            }
            audio.src = src;
            audio.load();
            clearLoadTimer();
            const element = audio;
            loadTimer = setTimeout(() => {
                if (!isDestroyed && element === audio && element.readyState < HTMLMediaElement.HAVE_CURRENT_DATA) {
                    events.onError("Сервер аудио не отвечает");
                }
            }, LOAD_TIMEOUT);
        },
        play() {
            trackAudioElement(audio);
            audio.play().catch(() => {
                if (!isDestroyed) {
                    events.onPlayingChange(false);
                }
            });
        },
        pause() {
            audio.pause();
        },
        seek(seconds) {
            audio.currentTime = seconds;
        },
        setVolume(value) {
            volume = value;
            audio.volume = value;
        },
        destroy() {
            isDestroyed = true;
            clearLoadTimer();
            dispose(audio);
        },
    };
}
