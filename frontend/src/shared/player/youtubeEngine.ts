import { LOAD_TIMEOUT, createHiddenBox, loadScript, withTimeout } from "./hiddenHost.ts";
import type { EngineEvents, PlayerEngine } from "./types.ts";

type YouTubePlayer = {
    playVideo: () => void
    pauseVideo: () => void
    stopVideo: () => void
    loadVideoById: (videoId: string) => void
    cueVideoById: (videoId: string) => void
    seekTo: (seconds: number, allowSeekAhead: boolean) => void
    setVolume: (volume: number) => void
    getCurrentTime: () => number
    getDuration: () => number
    destroy: () => void
}

type YouTubeApi = {
    Player: new (element: HTMLElement, options: object) => YouTubePlayer
}

declare global {
    interface Window {
        YT?: YouTubeApi
        onYouTubeIframeAPIReady?: () => void
    }
}

type ActiveController = {
    videoId: string
    wantsToPlay: boolean
    volume: number
    events: EngineEvents
    onReady: () => void
}

let apiReady: Promise<YouTubeApi> | null = null;
let sharedPlayer: YouTubePlayer | null = null;
let sharedBox: HTMLDivElement | null = null;
let sharedReady = false;
let activeController: ActiveController | null = null;

function resetSharedPlayer() {
    sharedReady = false;
    try {
        sharedPlayer?.destroy();
    } catch {
        // ignore teardown errors
    }
    sharedPlayer = null;
    sharedBox?.remove();
    sharedBox = null;
}

function loadYouTubeApi() {
    if (apiReady === null) {
        const loading = new Promise<YouTubeApi>((resolve, reject) => {
            if (window.YT?.Player) {
                resolve(window.YT);
                return;
            }
            window.onYouTubeIframeAPIReady = () => resolve(window.YT as YouTubeApi);
            loadScript("https://www.youtube.com/iframe_api").catch(reject);
        });
        apiReady = withTimeout(loading, "Плеер YouTube не отвечает");
        apiReady.catch(() => {
            apiReady = null;
        });
    }
    return apiReady;
}

function describeYoutubeError(code: number) {
    if (code === 2) {
        return "YouTube не нашёл это видео: неверная ссылка";
    }
    if (code === 5) {
        return "Браузер не смог проиграть это видео YouTube";
    }
    if (code === 100) {
        return "Видео удалено или стало приватным";
    }
    if (code === 101 || code === 150) {
        return "Автор видео запретил воспроизведение на других сайтах";
    }
    return "YouTube не разрешает проиграть это видео здесь";
}

export function createYouTubeEngine(events: EngineEvents): PlayerEngine {
    let isDestroyed = false;
    let timer: number | undefined;
    let readyTimer: number | undefined;

    const controller: ActiveController = {
        videoId: "",
        wantsToPlay: false,
        volume: 1,
        events,
        onReady: () => {
            clearTimeout(readyTimer);
        },
    };

    function sendTime() {
        if (sharedPlayer && sharedReady && activeController === controller && !isDestroyed) {
            events.onTime(sharedPlayer.getCurrentTime(), sharedPlayer.getDuration());
        }
    }

    return {
        async load(videoId) {
            const api = await loadYouTubeApi();
            if (isDestroyed) {
                return;
            }

            controller.videoId = videoId;
            activeController = controller;
            timer = setInterval(sendTime, 250);

            if (sharedPlayer && sharedReady) {
                sharedPlayer.setVolume(controller.volume * 100);
                if (controller.wantsToPlay) {
                    sharedPlayer.loadVideoById(videoId);
                } else {
                    sharedPlayer.cueVideoById(videoId);
                }
                return;
            }

            if (!sharedPlayer) {
                sharedBox = createHiddenBox();
                const element = document.createElement("div");
                sharedBox.appendChild(element);

                sharedPlayer = new api.Player(element, {
                    videoId: videoId,
                    width: 200,
                    height: 200,
                    playerVars: { autoplay: 0, controls: 0, playsinline: 1, disablekb: 1 },
                    events: {
                        onReady: () => {
                            sharedReady = true;
                            const current = activeController;
                            if (!current || !sharedPlayer) {
                                return;
                            }
                            current.onReady();
                            sharedPlayer.setVolume(current.volume * 100);
                            if (current.videoId !== videoId) {
                                if (current.wantsToPlay) {
                                    sharedPlayer.loadVideoById(current.videoId);
                                } else {
                                    sharedPlayer.cueVideoById(current.videoId);
                                }
                            } else if (current.wantsToPlay) {
                                sharedPlayer.playVideo();
                            }
                        },
                        onStateChange: (event: { data: number }) => {
                            const current = activeController;
                            if (!current) {
                                return;
                            }
                            if (event.data === 1) {
                                current.events.onPlayingChange(true);
                            }
                            if (event.data === 2) {
                                current.events.onPlayingChange(false);
                            }
                            if (event.data === 0) {
                                current.events.onPlayingChange(false);
                                current.events.onEnded();
                            }
                        },
                        onError: (event: { data: number }) => {
                            const current = activeController;
                            if (current) {
                                current.events.onError(describeYoutubeError(event.data));
                            }
                        },
                    },
                });
            }

            readyTimer = setTimeout(() => {
                if (!sharedReady && activeController === controller && !isDestroyed) {
                    resetSharedPlayer();
                    events.onError("Плеер YouTube не отвечает");
                }
            }, LOAD_TIMEOUT);
        },
        play() {
            controller.wantsToPlay = true;
            if (sharedPlayer && sharedReady && activeController === controller) {
                sharedPlayer.playVideo();
            }
        },
        pause() {
            controller.wantsToPlay = false;
            if (sharedPlayer && sharedReady && activeController === controller) {
                sharedPlayer.pauseVideo();
            }
        },
        seek(seconds) {
            if (sharedPlayer && sharedReady && activeController === controller) {
                sharedPlayer.seekTo(seconds, true);
            }
        },
        setVolume(newVolume) {
            controller.volume = newVolume;
            if (sharedPlayer && sharedReady && activeController === controller) {
                sharedPlayer.setVolume(newVolume * 100);
            }
        },
        destroy() {
            isDestroyed = true;
            clearInterval(timer);
            clearTimeout(readyTimer);
            if (activeController === controller) {
                activeController = null;
                if (sharedPlayer && sharedReady) {
                    try {
                        sharedPlayer.stopVideo();
                    } catch {
                        // ignore stop errors
                    }
                }
            }
        },
    };
}
