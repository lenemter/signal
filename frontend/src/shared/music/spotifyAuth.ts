export const SPOTIFY_SCOPES = [
    "streaming",
    "user-read-email",
    "user-read-private",
    "user-library-read",
    "user-library-modify",
    "playlist-read-private",
    "playlist-read-collaborative",
    "user-read-playback-state",
    "user-modify-playback-state",
].join(" ");

export const SPOTIFY_CALLBACK_PATH = "/spotify-callback";
export const SPOTIFY_CHANNEL = "spotify-oauth";

export function getSpotifyRedirectUri(): string {
    return `${window.location.origin}${SPOTIFY_CALLBACK_PATH}`;
}

export function isLocalhostHttp(): boolean {
    return window.location.protocol === "http:" && window.location.hostname === "localhost";
}

export function getLoopbackAppUrl(): string {
    const port = window.location.port ? `:${window.location.port}` : "";
    return `http://127.0.0.1${port}${window.location.pathname}${window.location.search}`;
}

function toBase64Url(bytes: Uint8Array): string {
    let binary = "";
    for (let i = 0; i < bytes.length; i++) {
        binary += String.fromCharCode(bytes[i]);
    }
    return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

export function generateRandomString(length = 64): string {
    const bytes = new Uint8Array(length);
    crypto.getRandomValues(bytes);
    return toBase64Url(bytes).slice(0, length);
}

export async function generatePkceChallenge(verifier: string): Promise<string> {
    const data = new TextEncoder().encode(verifier);
    const digest = await crypto.subtle.digest("SHA-256", data);
    return toBase64Url(new Uint8Array(digest));
}
