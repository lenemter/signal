const HAD_PLAYLISTS_KEY = "signal-continue-had-playlists";

export function readHadContinuePlaylists() {
    try {
        return localStorage.getItem(HAD_PLAYLISTS_KEY) !== "0";
    } catch {
        return true;
    }
}

export function saveHadContinuePlaylists(hasPlaylists: boolean) {
    try {
        localStorage.setItem(HAD_PLAYLISTS_KEY, hasPlaylists ? "1" : "0");
    } catch {
        // ignore storage errors
    }
}

export function clearContinueListeningStorage() {
    try {
        localStorage.removeItem(HAD_PLAYLISTS_KEY);
    } catch {
        // ignore storage errors
    }
}
