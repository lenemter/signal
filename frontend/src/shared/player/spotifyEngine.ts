import { fetchSpotifyToken } from "../api.ts";
import { LOAD_TIMEOUT, loadScript, withTimeout } from "./hiddenHost.ts";
import type { EngineEvents, PlayerEngine } from "./types.ts";

type SpotifyPlaybackState = {
    paused: boolean
    loading?: boolean
    position: number
    duration: number
    track_window?: {
        current_track?: { uri?: string }
        previous_tracks?: Array<{ uri?: string }>
    }
}

type SpotifyPlayer = {
    connect: () => Promise<boolean>
    disconnect: () => void
    addListener: (event: string, cb: (payload: never) => void) => boolean
    getCurrentState: () => Promise<SpotifyPlaybackState | null>
    setVolume: (volume: number) => Promise<void>
    pause: () => Promise<void>
    resume: () => Promise<void>
    seek: (positionMs: number) => Promise<void>
}

type SpotifySdk = {
    Player: new (options: {
        name: string
        getOAuthToken: (cb: (token: string) => void) => void
        volume?: number
    }) => SpotifyPlayer
}

declare global {
    interface Window {
        Spotify?: SpotifySdk
        onSpotifyWebPlaybackSDKReady?: () => void
    }
}

let sdkReady: Promise<SpotifySdk> | null = null;

function loadSpotifySdk(): Promise<SpotifySdk> {
    if (sdkReady === null) {
        const loading = new Promise<SpotifySdk>((resolve, reject) => {
            if (window.Spotify?.Player) {
                resolve(window.Spotify);
                return;
            }
            window.onSpotifyWebPlaybackSDKReady = () => {
                if (window.Spotify) {
                    resolve(window.Spotify);
                } else {
                    reject(new Error("Spotify Web Playback SDK не инициализировался"));
                }
            };
            loadScript("https://sdk.scdn.co/spotify-player.js").catch(reject);
        });
        sdkReady = withTimeout(loading, "Плеер Spotify не отвечает");
        sdkReady.catch(() => {
            sdkReady = null;
        });
    }
    return sdkReady;
}

type ActiveHandlers = {
    onState: (state: SpotifyPlaybackState | null) => void
    onError: (message: string) => void
}

let sharedPlayer: SpotifyPlayer | null = null;
let sharedDeviceId: string | null = null;
let sharedConnectPromise: Promise<string> | null = null;
let activeHandlers: ActiveHandlers | null = null;
let lastSharedUri = "";
let isDeviceRegistered = false;

async function ensureSharedPlayer(initialVolume: number): Promise<{ player: SpotifyPlayer; deviceId: string }> {
    if (sharedPlayer && sharedDeviceId) {
        return { player: sharedPlayer, deviceId: sharedDeviceId };
    }

    if (!sharedConnectPromise) {
        sharedConnectPromise = (async () => {
            const sdk = await loadSpotifySdk();
            const player = new sdk.Player({
                name: "Signal Web Player",
                volume: initialVolume,
                getOAuthToken: (cb) => {
                    fetchSpotifyToken()
                        .then((token) => cb(token))
                        .catch((err) => {
                            activeHandlers?.onError(
                                err instanceof Error ? err.message : "Не удалось получить токен Spotify",
                            );
                        });
                },
            });

            const readyDevice = new Promise<string>((resolve, reject) => {
                const timer = setTimeout(() => {
                    reject(
                        new Error(
                            "Плеер Spotify не отвечает — отключите блокировщик рекламы (AdBlock/uBlock) и проверьте DRM (Widevine)",
                        ),
                    );
                }, LOAD_TIMEOUT);

                player.addListener("ready", ((payload: { device_id: string }) => {
                    clearTimeout(timer);
                    sharedDeviceId = payload.device_id;
                    resolve(payload.device_id);
                }) as (payload: never) => void);

                player.addListener("not_ready", (() => {
                    sharedDeviceId = null;
                    isDeviceRegistered = false;
                }) as (payload: never) => void);

                player.addListener("player_state_changed", ((state: SpotifyPlaybackState | null) => {
                    if (!activeHandlers) {
                        if (state && !state.paused) {
                            void player.pause().catch(() => {});
                        }
                        return;
                    }
                    activeHandlers.onState(state);
                }) as (payload: never) => void);

                const onSdkError = (fallback: string) => ((err: { message?: string }) => {
                    const msg = err?.message || fallback;
                    clearTimeout(timer);
                    reject(new Error(msg));
                    activeHandlers?.onError(msg);
                }) as (payload: never) => void;

                player.addListener("initialization_error", onSdkError("Браузер не поддерживает Spotify Web Playback SDK"));
                player.addListener("authentication_error", onSdkError("Сессия Spotify истекла — перепривяжите аккаунт"));
                player.addListener("account_error", onSdkError("Для воспроизведения требуется подписка Spotify Premium"));
                player.addListener("playback_error", ((err: { message?: string }) => {
                    activeHandlers?.onError(err?.message || "Spotify не смог воспроизвести этот трек");
                }) as (payload: never) => void);
            });

            const connected = await player.connect();
            if (!connected) {
                throw new Error(
                    "Не удалось подключиться к плееру Spotify — отключите блокировщик рекламы (AdBlock/uBlock) для этого сайта",
                );
            }

            sharedPlayer = player;
            return await readyDevice;
        })().catch((err) => {
            sharedPlayer?.disconnect();
            sharedPlayer = null;
            sharedDeviceId = null;
            sharedConnectPromise = null;
            isDeviceRegistered = false;
            throw err;
        });
    }

    const deviceId = await sharedConnectPromise;
    return { player: sharedPlayer!, deviceId };
}

async function waitForDeviceRegistered(
    deviceId: string,
    token: string,
    isCancelled: () => boolean,
    signal?: AbortSignal,
): Promise<void> {
    for (let i = 0; i < 12; i++) {
        if (isCancelled()) {
            return;
        }
        const res = await fetch("https://api.spotify.com/v1/me/player/devices", {
            headers: { "Authorization": `Bearer ${token}` },
            signal,
        }).catch(() => null);
        if (res?.ok) {
            const data = await res.json().catch(() => null);
            const devices = Array.isArray(data?.devices) ? data.devices : [];
            if (devices.some((d: { id?: string }) => d.id === deviceId)) {
                return;
            }
        }
        await new Promise((resolve) => setTimeout(resolve, 350));
    }
}

export function createSpotifyEngine(events: EngineEvents): PlayerEngine {
    let player: SpotifyPlayer | null = null;
    let deviceId: string | null = null;
    let targetUri = "";
    let hasStartedTrack = false;
    let isStarting = false;
    let explicitlyPaused = false;
    let volume = 1;
    let isDestroyed = false;
    let timer: ReturnType<typeof setInterval> | undefined;
    let wasPlaying = false;
    let lastPos = 0;
    let lastDuration = 0;
    let endedFired = false;
    let pendingStartMs = 0;
    let resolveAudioReady: (() => void) | null = null;
    let cmdQueue: Promise<void> = Promise.resolve();
    const abortController = new AbortController();

    function enqueueCmd(fn: () => Promise<void> | undefined) {
        cmdQueue = cmdQueue.then(async () => {
            if (!isDestroyed) {
                await fn()?.catch(() => {});
            }
        });
    }

    const previousUri = lastSharedUri;

    function isStaleTrackState(state: SpotifyPlaybackState): boolean {
        const currentUri = state.track_window?.current_track?.uri;
        return Boolean(previousUri && previousUri !== targetUri && currentUri === previousUri);
    }

    const handlers: ActiveHandlers = {
        onState(state) {
            if (isDestroyed || !state || !hasStartedTrack || isStaleTrackState(state)) {
                return;
            }
            if (state.loading) {
                return;
            }
            if (resolveAudioReady) {
                resolveAudioReady();
                resolveAudioReady = null;
            }
            const playing = !state.paused;
            const prevWasPlaying = wasPlaying;
            const finished =
                wasPlaying &&
                state.paused &&
                state.position === 0 &&
                lastDuration > 0 &&
                lastPos >= lastDuration - 2000;

            wasPlaying = playing;
            if (state.position !== lastPos || state.duration !== lastDuration) {
                lastPos = state.position;
                lastDuration = state.duration;
                events.onTime(state.position / 1000, state.duration / 1000);
            }

            if (finished && !endedFired) {
                endedFired = true;
                events.onPlayingChange(false);
                events.onEnded();
                return;
            }

            if (playing !== prevWasPlaying) {
                events.onPlayingChange(playing);
            }
        },
        onError(message) {
            if (!isDestroyed) {
                events.onError(message);
            }
        },
    };

    async function startTrackOnDevice(positionMs = 0) {
        if (!deviceId || !targetUri || isStarting || isDestroyed) {
            return;
        }
        isStarting = true;
        try {
            const token = await fetchSpotifyToken();
            if (isDestroyed || !deviceId) {
                return;
            }

            if (!isDeviceRegistered) {
                await waitForDeviceRegistered(deviceId, token, () => isDestroyed, abortController.signal);
                isDeviceRegistered = true;
            }
            if (isDestroyed || !deviceId) {
                return;
            }

            hasStartedTrack = true;
            lastSharedUri = targetUri;
            endedFired = false;
            wasPlaying = false;
            lastPos = positionMs;

            const audioReadyPromise = explicitlyPaused
                ? Promise.resolve()
                : new Promise<void>((resolve) => {
                      let done = false;
                      const finish = () => {
                          if (!done) {
                              done = true;
                              clearTimeout(timeout);
                              resolveAudioReady = null;
                              resolve();
                          }
                      };
                      const timeout = setTimeout(finish, 4000);
                      resolveAudioReady = finish;
                  });

            const playBody = positionMs > 0
                ? { uris: [targetUri], position_ms: positionMs }
                : { uris: [targetUri] };

            const retryDelays = [500, 1000];
            let res: Response | null = null;
            for (let attempt = 0; attempt <= retryDelays.length; attempt++) {
                if (isDestroyed || !deviceId) {
                    resolveAudioReady?.();
                    return;
                }
                res = await fetch(
                    `https://api.spotify.com/v1/me/player/play?device_id=${encodeURIComponent(deviceId)}`,
                    {
                        method: "PUT",
                        headers: {
                            "Authorization": `Bearer ${token}`,
                            "Content-Type": "application/json",
                        },
                        body: JSON.stringify(playBody),
                        signal: abortController.signal,
                    },
                ).catch((err) => {
                    if (isDestroyed || (err instanceof DOMException && err.name === "AbortError")) {
                        return null;
                    }
                    throw err;
                });
                if (isDestroyed || !res) {
                    resolveAudioReady?.();
                    if (isDestroyed) {
                        void sharedPlayer?.pause().catch(() => {});
                    }
                    return;
                }
                if (res.status !== 404 || attempt === retryDelays.length) {
                    break;
                }
                await new Promise((resolve) => setTimeout(resolve, retryDelays[attempt]));
            }
            if (!res || isDestroyed) {
                resolveAudioReady?.();
                if (isDestroyed) {
                    void sharedPlayer?.pause().catch(() => {});
                }
                return;
            }
            if (!res.ok) {
                hasStartedTrack = false;
                resolveAudioReady?.();
                const body = await res.json().catch(() => null);
                const msg = body?.error?.message || `Spotify вернул ошибку (${res.status})`;
                if (!isDestroyed) {
                    events.onError(msg);
                }
                return;
            }
            isDeviceRegistered = true;
            if (explicitlyPaused) {
                await player?.pause().catch(() => {});
                return;
            }
            await audioReadyPromise;
        } catch (err) {
            if (!isDestroyed) {
                events.onError(err instanceof Error ? err.message : "Не удалось запустить трек в Spotify");
            }
        } finally {
            isStarting = false;
        }
    }

    async function pollState() {
        if (!player || isDestroyed || !hasStartedTrack) {
            return;
        }
        const state = await player.getCurrentState().catch(() => null);
        if (!state || isDestroyed || isStaleTrackState(state) || state.loading || state.paused) {
            return;
        }
        if (resolveAudioReady) {
            resolveAudioReady();
            resolveAudioReady = null;
        }
        if (state.position !== lastPos || state.duration !== lastDuration) {
            lastPos = state.position;
            lastDuration = state.duration;
            events.onTime(state.position / 1000, state.duration / 1000);
        }
    }

    return {
        async load(uri) {
            targetUri = uri;
            activeHandlers = handlers;
            try {
                const ready = await ensureSharedPlayer(volume);
                if (isDestroyed) {
                    return;
                }
                player = ready.player;
                deviceId = ready.deviceId;
                await player.setVolume(volume).catch(() => {});
                timer = setInterval(() => {
                    void pollState();
                }, 250);
                await startTrackOnDevice();
            } catch (err) {
                if (!isDestroyed) {
                    events.onError(err instanceof Error ? err.message : "Не удалось подключиться к плееру Spotify");
                }
            }
        },
        play() {
            explicitlyPaused = false;
            if (!hasStartedTrack || endedFired) {
                if (deviceId) {
                    const startMs = pendingStartMs;
                    pendingStartMs = 0;
                    void startTrackOnDevice(startMs);
                }
                return;
            }
            enqueueCmd(() => (explicitlyPaused ? undefined : player?.resume()));
        },
        pause() {
            explicitlyPaused = true;
            if (hasStartedTrack) {
                enqueueCmd(() => (explicitlyPaused ? player?.pause() : undefined));
            }
        },
        seek(seconds) {
            const ms = Math.max(0, Math.round(seconds * 1000));
            if (!hasStartedTrack || endedFired) {
                pendingStartMs = ms;
                return;
            }
            enqueueCmd(() => player?.seek(ms));
        },
        setVolume(newVolume) {
            volume = newVolume;
            void player?.setVolume(newVolume).catch(() => {});
        },
        destroy() {
            isDestroyed = true;
            abortController.abort();
            clearInterval(timer);
            if (resolveAudioReady) {
                resolveAudioReady();
                resolveAudioReady = null;
            }
            if (activeHandlers === handlers) {
                activeHandlers = null;
            }
            if (hasStartedTrack || isStarting) {
                void (player ?? sharedPlayer)?.pause().catch(() => {});
            }
            player = null;
            deviceId = null;
        },
    };
}
