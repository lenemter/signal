import { logout } from "./api.ts";
import { clearArtistCache } from "./artistCache.ts";
import { clearContinueListeningStorage } from "./continueListening.ts";
import { clearSkipConfirmStorage } from "./confirm.ts";
import { clearLikedCache } from "./favorites.ts";
import { clearHistoryCache } from "./history.ts";
import { clearSessionStorage } from "./player/session.ts";
import { clearTrimsCache } from "./player/trims.ts";
import { clearUserPlaylistsCache } from "./playlists.ts";
import { clearSavedAlbumsCache } from "./savedAlbums.ts";
import { clearSearchCache } from "./searchCache.ts";

const SPOTIFY_CLIENT_ID_KEY = "signal-spotify-client-id";

export function clearLocalData() {
    logout();
    clearSessionStorage();
    clearSkipConfirmStorage();
    try {
        localStorage.removeItem(SPOTIFY_CLIENT_ID_KEY);
    } catch {
        // ignore storage errors
    }
    clearLikedCache();
    clearHistoryCache();
    clearUserPlaylistsCache();
    clearSavedAlbumsCache();
    clearTrimsCache();
    clearSearchCache();
    clearArtistCache();
    clearContinueListeningStorage();
}
