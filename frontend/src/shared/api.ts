import type { Service, User } from "./types.ts";
import type {
    AlbumRead,
    ArtistProfileRead,
    ArtistRadioResponse,
    DeviceCode,
    MusicSearchResponse,
    MyFavoritesResponse,
    MyPlaylistsResponse,
    PlaybackInfo,
    PlaylistPlayRead,
    PlaylistRead,
    RecommendationFeedbackRequest,
    RecommendationFeedbackResponse,
    ServiceConnection,
    ServiceId,
    ServiceItem,
    TrackRead,
    TrackRef,
    TrackTrimRead,
    UserPlaylistRead,
    WaveNextResponse,
    WaveResponse,
} from "./music/types.ts";

const TOKENS_KEY = "signal-tokens";
const USER_KEY = "signal-user";

type Tokens = {
    access: string
    refresh: string
}

const translations = [
    { text: "No active account found", message: "Неверная почта или пароль" },
    { text: "already exists", message: "Пользователь с такой почтой уже зарегистрирован" },
    { text: "valid email", message: "Введите корректную почту" },
    { text: "at least 8 characters", message: "Пароль должен быть не короче 8 символов" },
    { text: "Token has expired", message: "Сессия истекла, войдите снова" },
    { text: "Could not validate token", message: "Сессия истекла, войдите снова" },
    { text: "Not authenticated", message: "Нужно войти в аккаунт" },
    { text: "Unsupported audio format", message: "Такой формат не поддерживается — нужен MP3, WAV, FLAC, OGG, M4A или AAC" },
    { text: "exceeds maximum size", message: "Файл больше 50 МБ" },
    { text: "CLIENT_ID and CLIENT_SECRET", message: "Вход через YouTube ещё не настроен на сервере" },
];

function translate(message: string) {
    for (const item of translations) {
        if (message.includes(item.text)) {
            return item.message;
        }
    }
    return message;
}

export class ApiError extends Error {
    status: number

    constructor(message: string, status: number) {
        super(message);
        this.status = status;
    }
}

function getErrorMessage(data: Record<string, unknown>) {
    const detail = data.detail;

    if (typeof detail === "string") {
        return translate(detail);
    }

    if (Array.isArray(detail) && detail.length > 0) {
        const first = detail[0] as Record<string, unknown>;
        return translate(String(first.msg ?? first));
    }

    for (const key in data) {
        const value = data[key];
        if (Array.isArray(value) && value.length > 0) {
            return translate(String(value[0]));
        }
    }

    return "Что-то пошло не так, попробуйте ещё раз";
}

function saveTokens(tokens: Tokens) {
    localStorage.setItem(TOKENS_KEY, JSON.stringify(tokens));
}

function loadTokens(): Tokens | null {
    const text = localStorage.getItem(TOKENS_KEY);
    if (text === null) {
        return null;
    }
    return JSON.parse(text);
}

function saveUser(user: User) {
    localStorage.setItem(USER_KEY, JSON.stringify(user));
}

export function loadUser(): User | null {
    const text = localStorage.getItem(USER_KEY);
    if (text === null || loadTokens() === null) {
        return null;
    }
    return JSON.parse(text);
}

export function getAccessToken() {
    const tokens = loadTokens();
    return tokens ? tokens.access : null;
}

async function sendRequest(url: string, options: RequestInit) {
    const token = getAccessToken();
    const headers: Record<string, string> = {
        Accept: "application/json",
        ...(options.headers as Record<string, string> || {}),
    };

    if (token && !headers["Authorization"]) {
        headers["Authorization"] = `Bearer ${token}`;
    }

    let response: Response;
    try {
        response = await fetch(url, { ...options, headers });
    } catch {
        throw new ApiError("Сервер недоступен, попробуйте позже", 0);
    }

    if (response.status === 204) {
        return null;
    }

    let data: any = {};
    try {
        data = await response.json();
    } catch {
        data = {};
    }

    if (!response.ok) {
        throw new ApiError(getErrorMessage(data), response.status);
    }

    return data;
}

async function requestJson(url: string, options: RequestInit = {}) {
    try {
        return await sendRequest(url, options);
    } catch (error) {
        const isAuthUrl = url.startsWith("/api/auth/token") || url.startsWith("/api/auth/login");
        if (error instanceof ApiError && error.status === 401 && !isAuthUrl && await refreshTokens()) {
            return sendRequest(url, options);
        }
        throw error;
    }
}

async function postJson(url: string, body: object) {
    return requestJson(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
    });
}

// ================= AUTH =================

export async function fetchMe(): Promise<User | null> {
    try {
        const data = await requestJson("/api/auth/me");
        const email = String(data.email);
        const name = data.display_name ? String(data.display_name) : email.split("@")[0];
        const user: User = { name, email };
        saveUser(user);
        return user;
    } catch {
        return null;
    }
}

export async function login(email: string, password: string, name?: string) {
    const data = await postJson("/api/auth/token", { email, password });
    saveTokens({ access: String(data.access_token), refresh: String(data.refresh_token) });
    const user: User = { name: name || email.split("@")[0], email };
    saveUser(user);

    const me = await fetchMe();
    return me ?? user;
}

export async function register(email: string, name: string, password: string) {
    await postJson("/api/auth/register", { email, display_name: name, password });
    return login(email, password, name);
}

let currentRefresh: Promise<boolean> | null = null;
const authExpiredListeners = new Set<() => void>();

export function subscribeAuthExpired(listener: () => void) {
    authExpiredListeners.add(listener);
    return () => {
        authExpiredListeners.delete(listener);
    };
}

function notifyAuthExpired() {
    logout();
    authExpiredListeners.forEach((listener) => listener());
}

async function requestNewTokens() {
    const tokens = loadTokens();
    if (tokens === null) {
        if (loadUser() !== null) {
            notifyAuthExpired();
        }
        return false;
    }

    try {
        const data = await sendRequest("/api/auth/token/refresh", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ refresh_token: tokens.refresh }),
        });
        saveTokens({ access: String(data.access_token), refresh: String(data.refresh_token ?? tokens.refresh) });
        return true;
    } catch (error) {
        if (error instanceof ApiError && (error.status === 400 || error.status === 401 || error.status === 422)) {
            notifyAuthExpired();
            return false;
        }
        return true;
    }
}

export function refreshTokens() {
    if (currentRefresh === null) {
        currentRefresh = requestNewTokens().finally(() => {
            currentRefresh = null;
        });
    }
    return currentRefresh;
}

export function logout() {
    localStorage.removeItem(TOKENS_KEY);
    localStorage.removeItem(USER_KEY);
}

// ================= SERVICES =================

export async function fetchServices(): Promise<Service[]> {
    const [items, connections]: [ServiceItem[], ServiceConnection[]] = await Promise.all([
        requestJson("/api/services"),
        requestJson("/api/services/connections"),
    ]);

    return connections.map((connection) => {
        const item = items.find((entry) => entry.service === connection.service);
        return {
            id: connection.service,
            code: connection.code,
            name: connection.name,
            shortName: item?.shortName ?? connection.name,
            online: connection.connected && connection.is_active,
            linked: connection.connected,
            accountName: connection.account_name ?? undefined,
        };
    });
}

export async function setServiceActive(service: string, isActive: boolean): Promise<Service[]> {
    await requestJson(`/api/services/${service}/toggle`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ is_active: isActive }),
    });
    return fetchServices();
}

export type VkLoginResult = {
    status: "connected" | "need_code" | "need_captcha"
    validation_type?: string
    phone_mask?: string
    invalid_code?: boolean
}

export async function loginVk(login: string, password: string, code?: string): Promise<VkLoginResult> {
    return postJson("/api/services/vk/login", { login, password, code });
}

export async function disconnectService(service: string): Promise<void> {
    await requestJson(`/api/services/${service}/disconnect`, { method: "DELETE" });
}

export async function startDeviceLink(service: string): Promise<DeviceCode> {
    return requestJson(`/api/services/${service}/oauth/device-code`, { method: "POST" });
}

export async function pollDeviceLink(service: string, deviceCode: string): Promise<{ status: string }> {
    return postJson(`/api/services/${service}/oauth/poll-token`, { device_code: deviceCode });
}

export async function fetchSpotifyOAuthConfig(): Promise<{ has_server_client: boolean; client_id: string | null }> {
    return requestJson("/api/services/spotify/oauth/config");
}

export async function exchangeSpotifyCode(params: {
    code: string
    code_verifier: string
    redirect_uri: string
    client_id?: string
}): Promise<{ status: string; service: string; account_name: string }> {
    return postJson("/api/services/spotify/oauth/exchange", params);
}

export async function fetchSpotifyToken(): Promise<string> {
    const data: { access_token: string } = await requestJson("/api/services/spotify/token");
    return data.access_token;
}

// ================= MUSIC & SEARCH =================

export type SearchMusicParams = {
    query: string
    services?: string[]
    types?: string[]
    limit?: number
    offset?: number
}

export async function searchMusic({ query, services, types, limit = 10, offset = 0 }: SearchMusicParams): Promise<MusicSearchResponse> {
    const params = new URLSearchParams();
    params.set("q", query);
    if (services && services.length > 0) params.set("services", services.join(","));
    if (types && types.length > 0) params.set("types", types.join(","));
    if (limit) params.set("limit", String(limit));
    if (offset > 0) params.set("offset", String(offset));

    return requestJson(`/api/music/search?${params.toString()}`);
}

export async function fetchTrack(service: string, serviceId: string): Promise<TrackRead> {
    return requestJson(`/api/music/tracks/${service}/${encodeURIComponent(serviceId)}`);
}

export async function fetchPlayback(service: string, serviceId: string): Promise<PlaybackInfo> {
    return requestJson(`/api/music/playback/${service}/${encodeURIComponent(serviceId)}`);
}

export async function fetchMyPlaylists(): Promise<MyPlaylistsResponse> {
    return requestJson("/api/music/me/playlists");
}

export async function fetchServicePlaylist(service: string, serviceId: string): Promise<PlaylistRead> {
    return requestJson(`/api/music/playlists/${service}/${encodeURIComponent(serviceId)}`);
}

export async function fetchServiceAlbum(service: string, serviceId: string): Promise<AlbumRead> {
    return requestJson(`/api/music/albums/${service}/${encodeURIComponent(serviceId)}`);
}

export async function fetchArtistProfile(params: {
    service?: ServiceId
    serviceId?: string
    name?: string
    services?: ServiceId[]
}): Promise<ArtistProfileRead> {
    const query = new URLSearchParams();
    if (params.name) {
        query.set("name", params.name);
    }
    if (params.services && params.services.length > 0) {
        query.set("services", params.services.join(","));
    }
    const qs = query.toString();
    if (params.service && params.serviceId) {
        return requestJson(
            `/api/music/artists/${encodeURIComponent(params.service)}/${encodeURIComponent(params.serviceId)}/profile${qs ? `?${qs}` : ""}`,
        );
    }
    return requestJson(`/api/music/artists/lookup/profile?${qs}`);
}

export async function fetchArtistRadio(params: {
    name: string
    sources?: { service: ServiceId, serviceId: string }[]
    seedTracks?: { service: ServiceId, serviceId: string }[]
    services?: ServiceId[]
    exclude?: string[]
    limit?: number
}): Promise<ArtistRadioResponse> {
    const query = new URLSearchParams({
        name: params.name,
        limit: String(params.limit ?? 20),
    });
    for (const src of params.sources ?? []) {
        query.append("source", `${src.service}:${src.serviceId}`);
    }
    for (const seed of params.seedTracks ?? []) {
        query.append("seed_track", `${seed.service}:${seed.serviceId}`);
    }
    if (params.services && params.services.length > 0) {
        query.set("services", params.services.join(","));
    }
    for (const key of params.exclude ?? []) {
        query.append("exclude", key);
    }
    return requestJson(`/api/music/artists/radio?${query.toString()}`);
}

export async function fetchArtistTracks(params: {
    name: string
    sources?: { service: ServiceId, serviceId: string }[]
    services?: ServiceId[]
    limit?: number
}): Promise<ArtistRadioResponse> {
    const query = new URLSearchParams({
        name: params.name,
        limit: String(params.limit ?? 200),
    });
    for (const src of params.sources ?? []) {
        query.append("source", `${src.service}:${src.serviceId}`);
    }
    if (params.services && params.services.length > 0) {
        query.set("services", params.services.join(","));
    }
    return requestJson(`/api/music/artists/tracks?${query.toString()}`);
}

export async function fetchTrackRadio(params: {
    service: ServiceId
    serviceId: string
    title?: string
    artist?: string
    services?: ServiceId[]
    exclude?: string[]
    limit?: number
}): Promise<ArtistRadioResponse> {
    const query = new URLSearchParams({
        service: params.service,
        service_id: params.serviceId,
        limit: String(params.limit ?? 20),
    });
    if (params.title) {
        query.set("title", params.title);
    }
    if (params.artist) {
        query.set("artist", params.artist);
    }
    if (params.services && params.services.length > 0) {
        query.set("services", params.services.join(","));
    }
    for (const key of params.exclude ?? []) {
        query.append("exclude", key);
    }
    return requestJson(`/api/music/tracks/radio?${query.toString()}`);
}

export async function fetchMyAlbums(): Promise<AlbumRead[]> {
    return requestJson("/api/music/me/albums");
}

export async function saveAlbumToLibrary(
    service: string,
    serviceId: string,
    meta?: {
        title?: string
        subtitle?: string
        artist?: string | null
        year?: number | null
        cover?: string | null
        tracks_count?: number | null
        external_url?: string | null
    },
): Promise<AlbumRead> {
    return requestJson(`/api/music/albums/${service}/${encodeURIComponent(serviceId)}/library`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(meta ?? {}),
    });
}

export async function removeAlbumFromLibrary(service: string, serviceId: string): Promise<void> {
    await requestJson(`/api/music/albums/${service}/${encodeURIComponent(serviceId)}/library`, {
        method: "DELETE",
    });
}

export async function hideServicePlaylist(service: string, serviceId: string): Promise<void> {
    await requestJson(`/api/music/playlists/${service}/${encodeURIComponent(serviceId)}/hide`, { method: "POST" });
}

export async function unhideServicePlaylist(service: string, serviceId: string): Promise<void> {
    await requestJson(`/api/music/playlists/${service}/${encodeURIComponent(serviceId)}/hide`, { method: "DELETE" });
}

export async function fetchFavorites(): Promise<MyFavoritesResponse> {
    return requestJson("/api/music/me/favorites?limit=100");
}

// ================= UPLOADS =================

export type UserFileRead = {
    id: number
    name: string
    artist: string
    type: string
    duration: number
    size: number
    audio_url: string
    cover_url: string | null
    is_edited: boolean
    created_at: string
}

export async function fetchUploadList(): Promise<UserFileRead[]> {
    return requestJson("/api/uploads");
}

export async function fetchUpload(id: number): Promise<UserFileRead> {
    return requestJson(`/api/uploads/${id}`);
}

export async function createUpload(file: Blob, fileName: string, extra: { title?: string, artist?: string, cover?: Blob | string } = {}): Promise<UserFileRead> {
    const form = new FormData();
    form.append("file", file, fileName);
    if (extra.title) form.append("title", extra.title);
    if (extra.artist) form.append("artist", extra.artist);
    if (extra.cover instanceof Blob) form.append("cover", extra.cover, "cover.jpg");
    else if (extra.cover) form.append("cover", extra.cover);
    return requestJson("/api/uploads", { method: "POST", body: form });
}

export async function updateUpload(id: number, info: { title?: string, artist?: string }): Promise<UserFileRead> {
    return requestJson(`/api/uploads/${id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(info),
    });
}

export async function setUploadCoverTemplate(id: number, template: string): Promise<UserFileRead> {
    return requestJson(`/api/uploads/${id}/cover`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ cover: template }),
    });
}

export async function setUploadCoverImage(id: number, image: Blob): Promise<UserFileRead> {
    const form = new FormData();
    form.append("file", image, image.type === "image/png" ? "cover.png" : "cover.jpg");
    return requestJson(`/api/uploads/${id}/cover`, { method: "PUT", body: form });
}

export async function removeUploadCover(id: number): Promise<UserFileRead> {
    return requestJson(`/api/uploads/${id}/cover`, { method: "DELETE" });
}

export async function removeUpload(id: number): Promise<void> {
    await requestJson(`/api/uploads/${id}`, { method: "DELETE" });
}

// ================= LIKES =================

export type LikeResult = TrackRead & { synced: boolean }

export async function fetchLikedPage(offset: number, limit: number): Promise<TrackRead[]> {
    return requestJson(`/api/music/me/liked?offset=${offset}&limit=${limit}`);
}

export async function likeTrack(service: string, serviceId: string, info: { title?: string, artist?: string, cover?: string, duration?: number }): Promise<LikeResult> {
    return requestJson(`/api/music/tracks/${service}/${encodeURIComponent(serviceId)}/like`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(info),
    });
}

export async function unlikeTrack(service: string, serviceId: string): Promise<LikeResult> {
    return requestJson(`/api/music/tracks/${service}/${encodeURIComponent(serviceId)}/like`, { method: "DELETE" });
}

export async function connectYouTubeWithHeaders(headers: Record<string, string>): Promise<void> {
    await postJson("/api/services/youtube/connect", { auth_json: JSON.stringify(headers) });
}

// ================= USER PLAYLISTS =================

export async function fetchUserPlaylists(): Promise<UserPlaylistRead[]> {
    return requestJson("/api/playlists");
}

export async function fetchUserPlaylistTracks(playlistId: string, offset: number, limit: number): Promise<TrackRead[]> {
    return requestJson(`/api/playlists/${encodeURIComponent(playlistId)}/tracks?offset=${offset}&limit=${limit}`);
}

export async function createUserPlaylist(name: string, tracks: TrackRef[] = []): Promise<UserPlaylistRead> {
    return requestJson("/api/playlists", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, tracks }),
    });
}

export async function renameUserPlaylist(playlistId: string, name: string): Promise<UserPlaylistRead> {
    return requestJson(`/api/playlists/${encodeURIComponent(playlistId)}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name }),
    });
}

export async function deleteUserPlaylist(playlistId: string): Promise<void> {
    await requestJson(`/api/playlists/${encodeURIComponent(playlistId)}`, { method: "DELETE" });
}

export async function addTrackToUserPlaylist(playlistId: string, track: TrackRef): Promise<UserPlaylistRead> {
    return requestJson(`/api/playlists/${encodeURIComponent(playlistId)}/tracks`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(track),
    });
}

export async function removeTrackFromUserPlaylist(playlistId: string, service: string, serviceId: string): Promise<UserPlaylistRead> {
    return requestJson(`/api/playlists/${encodeURIComponent(playlistId)}/tracks/${encodeURIComponent(service)}/${encodeURIComponent(serviceId)}`, {
        method: "DELETE",
    });
}

// ================= HISTORY =================

export async function fetchListeningHistory(offset = 0, limit = 100): Promise<TrackRead[]> {
    return requestJson(`/api/history/tracks?offset=${offset}&limit=${limit}`);
}

export async function recordTrackPlay(track: TrackRef): Promise<void> {
    await postJson("/api/history/tracks", track);
}

export async function deleteTrackFromHistory(service: string, serviceId: string): Promise<void> {
    await requestJson(`/api/history/tracks/${encodeURIComponent(service)}/${encodeURIComponent(serviceId)}`, {
        method: "DELETE",
    });
}

export async function clearListeningHistory(): Promise<void> {
    await requestJson("/api/history/tracks", {
        method: "DELETE",
    });
}

export async function fetchPlaylistPlays(): Promise<PlaylistPlayRead[]> {
    return requestJson("/api/history/playlists");
}

export async function recordPlaylistPlay(playlistId: string): Promise<PlaylistPlayRead> {
    return postJson("/api/history/playlists", { playlist_id: playlistId });
}

// ================= TRIMS =================

export async function fetchTrackTrims(): Promise<TrackTrimRead[]> {
    return requestJson("/api/trims");
}

export async function upsertTrackTrim(service: string, serviceId: string, start: number, end: number): Promise<TrackTrimRead> {
    return requestJson(`/api/trims/${encodeURIComponent(service)}/${encodeURIComponent(serviceId)}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ start, end }),
    });
}

export async function deleteTrackTrim(service: string, serviceId: string): Promise<void> {
    await requestJson(`/api/trims/${encodeURIComponent(service)}/${encodeURIComponent(serviceId)}`, {
        method: "DELETE",
    });
}

// ================= RECOMMENDATIONS =================

export async function fetchDailyWave(limit = 30, refresh = false): Promise<WaveResponse> {
    const params = new URLSearchParams({ limit: String(limit) });
    if (refresh) {
        params.set("refresh", "true");
    }
    return requestJson(`/api/recommendations/wave?${params.toString()}`);
}

export async function fetchNextWaveTracks(options: {
    limit?: number
    exclude?: string[]
    seedService?: ServiceId
    seedServiceId?: string
} = {}): Promise<WaveNextResponse> {
    const params = new URLSearchParams({ limit: String(options.limit ?? 15) });
    if (options.exclude) {
        for (const key of options.exclude) {
            params.append("exclude", key);
        }
    }
    if (options.seedService) {
        params.set("seed_service", options.seedService);
    }
    if (options.seedServiceId) {
        params.set("seed_service_id", options.seedServiceId);
    }
    return requestJson(`/api/recommendations/next?${params.toString()}`);
}

export async function fetchSimilarTracks(service: ServiceId, serviceId: string, limit = 20): Promise<TrackRead[]> {
    return requestJson(`/api/recommendations/similar/${encodeURIComponent(service)}/${encodeURIComponent(serviceId)}?limit=${limit}`);
}

export async function sendRecommendationFeedback(
    payload: RecommendationFeedbackRequest,
): Promise<RecommendationFeedbackResponse> {
    return postJson("/api/recommendations/feedback", payload);
}
