import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import {
    connectYouTubeWithHeaders,
    exchangeSpotifyCode,
    fetchSpotifyOAuthConfig,
    loginVk,
    pollDeviceLink,
} from "../shared/api.ts";
import {
    SPOTIFY_CHANNEL,
    SPOTIFY_SCOPES,
    generatePkceChallenge,
    generateRandomString,
    getLoopbackAppUrl,
    getSpotifyRedirectUri,
    isLocalhostHttp,
} from "../shared/music/spotifyAuth.ts";
import { parseBrowserHeaders, validateBrowserHeaders } from "../shared/music/youtubeHeaders.ts";
import { deviceLinkHints } from "../shared/music/services.ts";
import type { DeviceCode } from "../shared/music/types.ts";
import type { Service } from "../shared/types.ts";

const SPOTIFY_CLIENT_ID_KEY = "signal-spotify-client-id";

type ServiceLinkProps = {
    service: Service
    deviceCode: DeviceCode | null
    onLinked: () => void
    onRestart: () => void
    onCancel: () => void
}

function getCodeHint(validationType?: string, phoneMask?: string) {
    if (validationType === "2fa_app") {
        return "Введите код из приложения для двухфакторной аутентификации.";
    }
    if (validationType === "2fa_callreset") {
        return "Вам позвонят — введите последние 4 цифры номера.";
    }
    return phoneMask ? "Введите код, который VK прислал на " + phoneMask + "." : "Введите код, который прислал VK.";
}

function ServiceLink({ service, deviceCode, onLinked, onRestart, onCancel }: ServiceLinkProps) {
    const [error, setError] = useState("");
    const [isFinished, setIsFinished] = useState(false);
    const [isCopied, setIsCopied] = useState(false);
    const [login, setLogin] = useState("");
    const [password, setPassword] = useState("");
    const [code, setCode] = useState("");
    const [codeHint, setCodeHint] = useState("");
    const [isSending, setIsSending] = useState(false);
    const [rawHeaders, setRawHeaders] = useState("");
    const [spotifyClientId, setSpotifyClientId] = useState(() => {
        try {
            return localStorage.getItem(SPOTIFY_CLIENT_ID_KEY) ?? "";
        } catch {
            return "";
        }
    });
    const [hasServerSpotify, setHasServerSpotify] = useState(false);
    const [isRedirectCopied, setIsRedirectCopied] = useState(false);
    const spotifyCleanupRef = useRef<(() => void) | null>(null);

    useEffect(() => {
        if (service.id !== "spotify") {
            return;
        }
        let cancelled = false;
        fetchSpotifyOAuthConfig()
            .then((cfg) => {
                if (!cancelled) {
                    setHasServerSpotify(cfg.has_server_client);
                }
            })
            .catch(() => {});
        return () => {
            cancelled = true;
            spotifyCleanupRef.current?.();
            spotifyCleanupRef.current = null;
        };
    }, [service.id]);

    useEffect(() => {
        if (!deviceCode || isFinished) {
            return;
        }

        const timer = setInterval(async () => {
            try {
                const result = await pollDeviceLink(service.id, deviceCode.device_code);
                if (result.status === "connected") {
                    setIsFinished(true);
                    onLinked();
                }
            } catch (err) {
                setIsFinished(true);
                setError(err instanceof Error ? err.message : "Не удалось проверить вход");
            }
        }, Math.max(deviceCode.interval, 2) * 1000);

        const timeout = setTimeout(() => {
            setIsFinished(true);
            setError("Время на вход истекло");
        }, deviceCode.expires_in * 1000);

        return () => {
            clearInterval(timer);
            clearTimeout(timeout);
        };
    }, [deviceCode, isFinished, onLinked, service.id]);

    async function copyCode() {
        if (!deviceCode) {
            return;
        }
        try {
            await navigator.clipboard.writeText(deviceCode.user_code);
            setIsCopied(true);
        } catch {
            setIsCopied(false);
        }
    }

    async function handleVkSubmit(event: FormEvent) {
        event.preventDefault();
        if (login.trim() === "" || password === "") {
            setError("Введите логин и пароль VK");
            return;
        }
        if (codeHint && code.trim() === "") {
            setError("Введите код");
            return;
        }
        setIsSending(true);
        setError("");
        try {
            const result = await loginVk(login, password, codeHint ? code : undefined);
            if (result.status === "connected") {
                setPassword("");
                onLinked();
            } else if (result.status === "need_code") {
                setCodeHint(getCodeHint(result.validation_type, result.phone_mask));
                if (result.invalid_code) {
                    setError("Неверный код — попробуйте ещё раз");
                }
            } else if (result.status === "need_captcha") {
                setError("VK просит пройти проверку «я не робот». Войдите в VK в браузере, а затем попробуйте привязать снова через несколько минут.");
            }
        } catch (err) {
            setError(err instanceof Error ? err.message : "Не удалось привязать аккаунт");
        }
        setIsSending(false);
    }

    async function copyRedirectUri() {
        try {
            await navigator.clipboard.writeText(getSpotifyRedirectUri());
            setIsRedirectCopied(true);
        } catch {
            setIsRedirectCopied(false);
        }
    }

    async function handleSpotifySubmit(event: FormEvent) {
        event.preventDefault();
        const trimmedClientId = spotifyClientId.trim();
        if (!trimmedClientId && !hasServerSpotify) {
            setError("Введите Client ID из Spotify Developer Dashboard");
            return;
        }

        if (trimmedClientId) {
            try {
                localStorage.setItem(SPOTIFY_CLIENT_ID_KEY, trimmedClientId);
            } catch {
                // ignore storage errors
            }
        }

        setIsSending(true);
        setError("");

        try {
            const config = hasServerSpotify && !trimmedClientId ? await fetchSpotifyOAuthConfig() : null;
            const effectiveClientId = trimmedClientId || config?.client_id || "";
            if (!effectiveClientId) {
                setError("Не удалось определить Spotify Client ID");
                setIsSending(false);
                return;
            }

            const verifier = generateRandomString(64);
            const challenge = await generatePkceChallenge(verifier);
            const state = generateRandomString(32);
            const redirectUri = getSpotifyRedirectUri();

            const authUrl = new URL("https://accounts.spotify.com/authorize");
            authUrl.searchParams.set("response_type", "code");
            authUrl.searchParams.set("client_id", effectiveClientId);
            authUrl.searchParams.set("scope", SPOTIFY_SCOPES);
            authUrl.searchParams.set("redirect_uri", redirectUri);
            authUrl.searchParams.set("state", state);
            authUrl.searchParams.set("code_challenge_method", "S256");
            authUrl.searchParams.set("code_challenge", challenge);

            const popup = window.open(
                authUrl.toString(),
                "spotify-oauth",
                "width=520,height=720,menubar=no,toolbar=no",
            );
            if (!popup) {
                setError("Браузер заблокировал всплывающее окно. Разрешите popup и попробуйте снова.");
                setIsSending(false);
                return;
            }

            spotifyCleanupRef.current?.();
            let handled = false;
            let channel: BroadcastChannel | null = null;
            let pollPopup: ReturnType<typeof setInterval> | undefined;

            const cleanup = () => {
                window.removeEventListener("message", onMessage);
                channel?.close();
                clearInterval(pollPopup);
                spotifyCleanupRef.current = null;
            };
            spotifyCleanupRef.current = cleanup;

            const handleCallback = async (data: { type?: string; code?: string | null; error?: string | null; state?: string | null }) => {
                if (handled || data?.type !== SPOTIFY_CHANNEL || data.state !== state) {
                    return;
                }
                handled = true;
                cleanup();

                if (data.error || !data.code) {
                    setError(data.error ? `Spotify отклонил вход: ${data.error}` : "Spotify не вернул код авторизации");
                    setIsSending(false);
                    return;
                }

                try {
                    await exchangeSpotifyCode({
                        code: data.code,
                        code_verifier: verifier,
                        redirect_uri: redirectUri,
                        client_id: trimmedClientId || undefined,
                    });
                    onLinked();
                } catch (err) {
                    setError(err instanceof Error ? err.message : "Не удалось привязать Spotify");
                    setIsSending(false);
                }
            };

            const onMessage = (msg: MessageEvent) => {
                if (msg.origin !== window.location.origin) {
                    return;
                }
                void handleCallback(msg.data);
            };
            window.addEventListener("message", onMessage);

            try {
                channel = new BroadcastChannel(SPOTIFY_CHANNEL);
                channel.onmessage = (msg) => {
                    void handleCallback(msg.data);
                };
            } catch {
                // BroadcastChannel optional
            }

            pollPopup = setInterval(() => {
                if (popup.closed && !handled) {
                    cleanup();
                    setIsSending(false);
                }
            }, 400);
        } catch (err) {
            setError(err instanceof Error ? err.message : "Не удалось начать авторизацию Spotify");
            setIsSending(false);
        }
    }

    async function handleYouTubeSubmit(event: FormEvent) {
        event.preventDefault();
        if (rawHeaders.trim() === "") {
            setError("Вставьте заголовки запроса");
            return;
        }
        const headers = parseBrowserHeaders(rawHeaders);
        const problem = validateBrowserHeaders(headers);
        if (problem) {
            setError(problem);
            return;
        }
        setIsSending(true);
        setError("");
        try {
            await connectYouTubeWithHeaders(headers);
            setRawHeaders("");
            onLinked();
        } catch (err) {
            setError(err instanceof Error ? err.message : "Не удалось привязать YouTube Music");
        }
        setIsSending(false);
    }

    return (
        <div className="source-form">
            <span className="label">{service.name.toUpperCase()}</span>

            {deviceCode && !isFinished && (
                <>
                    <p className="modal-text">{deviceLinkHints[service.id]}</p>
                    <div className="device-code">
                        <span className="device-code-value">{deviceCode.user_code}</span>
                        <button className="link-plain section-link" onClick={copyCode}>
                            {isCopied ? "СКОПИРОВАНО" : "СКОПИРОВАТЬ"}
                        </button>
                    </div>
                    <button
                        className="button accent auth-submit"
                        onClick={() => window.open(deviceCode.verification_url, "_blank", "noopener")}
                    >
                        Открыть страницу входа
                    </button>
                    <p className="search-note">Ждём подтверждения…</p>
                </>
            )}

            {!deviceCode && service.id === "youtube" && (
                <form className="source-token" onSubmit={handleYouTubeSubmit}>
                    <p className="modal-text">
                        Вход через Google на сервере пока не настроен, поэтому привяжем аккаунт по заголовкам браузера:
                    </p>
                    <ol className="link-steps">
                        <li>
                            Откройте{" "}
                            <a href="https://music.youtube.com" target="_blank" rel="noreferrer">music.youtube.com</a>{" "}
                            и войдите в аккаунт.
                        </li>
                        <li>Нажмите F12, откройте вкладку «Сеть» (Network) и введите в фильтр <code>browse</code>.</li>
                        <li>Обновите страницу или откройте раздел «Библиотека» — появится запрос <code>browse</code> (тип POST).</li>
                        <li>
                            Нажмите на него, в «Заголовках запроса» (Request Headers) выделите всё и скопируйте.
                            В Firefox: правый клик по запросу → «Копировать» → «Копировать заголовки запроса».
                        </li>
                    </ol>
                    <label className="auth-field">
                        <span className="label">ЗАГОЛОВКИ ЗАПРОСА</span>
                        <textarea
                            className="headers-input"
                            value={rawHeaders}
                            rows={6}
                            spellCheck={false}
                            placeholder={"accept: */*\ncookie: ...\nuser-agent: ..."}
                            onChange={(event) => setRawHeaders(event.target.value)}
                        />
                    </label>
                    <p className="search-note">
                        В заголовках есть cookie вашего аккаунта — они сохраняются только на нашем сервере. Чтобы отозвать доступ, выйдите из аккаунта на music.youtube.com или отключите сервис здесь.
                    </p>
                    <button className="button accent auth-submit" type="submit" disabled={isSending}>
                        {isSending ? "Проверяем…" : "Привязать"}
                    </button>
                </form>
            )}

            {!deviceCode && service.id === "vk" && (
                <form className="source-token" onSubmit={handleVkSubmit}>
                    <p className="modal-text">
                        Войдите своим аккаунтом VK. Пароль нужен только для входа — мы его не сохраняем.
                    </p>
                    <label className="auth-field">
                        <span className="label">ТЕЛЕФОН ИЛИ ПОЧТА</span>
                        <input
                            value={login}
                            autoComplete="username"
                            disabled={codeHint !== ""}
                            onChange={(event) => setLogin(event.target.value)}
                        />
                    </label>
                    <label className="auth-field">
                        <span className="label">ПАРОЛЬ</span>
                        <input
                            type="password"
                            value={password}
                            autoComplete="current-password"
                            disabled={codeHint !== ""}
                            onChange={(event) => setPassword(event.target.value)}
                        />
                    </label>
                    {codeHint && (
                        <label className="auth-field">
                            <span className="label">КОД ПОДТВЕРЖДЕНИЯ</span>
                            <span className="modal-text">{codeHint}</span>
                            <input
                                value={code}
                                inputMode="numeric"
                                autoComplete="one-time-code"
                                onChange={(event) => setCode(event.target.value)}
                            />
                        </label>
                    )}
                    <button className="button accent auth-submit" type="submit" disabled={isSending}>
                        {isSending ? "Проверяем…" : codeHint ? "Подтвердить" : "Войти"}
                    </button>
                </form>
            )}

            {!deviceCode && service.id === "spotify" && (
                <form className="source-token" onSubmit={handleSpotifySubmit}>
                    <p className="modal-text">
                        Для воспроизведения в браузере требуется подписка <strong>Spotify Premium</strong>.
                        {hasServerSpotify
                            ? " Можно войти сразу или указать собственный Client ID."
                            : " Создайте приложение в Spotify Developer Dashboard и вставьте Client ID:"}
                    </p>
                    <ol className="link-steps">
                        <li>
                            Откройте{" "}
                            <a href="https://developer.spotify.com/dashboard" target="_blank" rel="noreferrer">
                                developer.spotify.com/dashboard
                            </a>{" "}
                            и нажмите <strong>Create app</strong>.
                        </li>
                        <li>
                            В поле <strong>Redirect URI</strong> добавьте адрес формата{" "}
                            <code>https://...</code> (для сайта) или <code>http://127.0.0.1:...</code> (локально; <code>localhost</code> Spotify не принимает):
                            {isLocalhostHttp() ? (
                                <p className="auth-error" style={{ marginTop: "6px" }}>
                                    Сейчас сайт открыт по <code>localhost</code> — Spotify отклонит такой Redirect URI.{" "}
                                    <a href={getLoopbackAppUrl()} style={{ color: "inherit", textDecoration: "underline" }}>
                                        Откройте приложение через 127.0.0.1
                                    </a>{" "}
                                    (или используйте <code>https://</code>).
                                </p>
                            ) : (
                                <div className="device-code" style={{ marginTop: "6px" }}>
                                    <span className="device-code-value" style={{ fontSize: "12px", wordBreak: "break-all" }}>
                                        {getSpotifyRedirectUri()}
                                    </span>
                                    <button type="button" className="link-plain section-link" onClick={copyRedirectUri}>
                                        {isRedirectCopied ? "СКОПИРОВАНО" : "СКОПИРОВАТЬ"}
                                    </button>
                                </div>
                            )}
                        </li>
                        <li>В разделе APIs выберите <strong>Web API</strong> и <strong>Web Playback SDK</strong>, затем скопируйте <strong>Client ID</strong>.</li>
                    </ol>
                    <label className="auth-field">
                        <span className="label">
                            {hasServerSpotify ? "SPOTIFY CLIENT ID (НЕОБЯЗАТЕЛЬНО)" : "SPOTIFY CLIENT ID"}
                        </span>
                        <input
                            value={spotifyClientId}
                            spellCheck={false}
                            placeholder={hasServerSpotify ? "Используется ключ сервера" : "Например: 1a2b3c4d5e6f..."}
                            onChange={(event) => setSpotifyClientId(event.target.value)}
                        />
                    </label>
                    <button className="button accent auth-submit" type="submit" disabled={isSending}>
                        {isSending ? "Ожидаем вход…" : "Войти через Spotify"}
                    </button>
                </form>
            )}

            {error && <p className="auth-error">{error}</p>}

            <div className="source-form-actions">
                {deviceCode && isFinished && error && (
                    <button className="button accent small" onClick={onRestart}>Попробовать снова</button>
                )}
                <button className="button outline-light small" onClick={onCancel}>Отмена</button>
            </div>
        </div>
    )
}

export default ServiceLink
