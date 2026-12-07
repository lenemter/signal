import { createContext, useContext } from "react";
import type { Service, Track, User, UserFile } from "./types.ts";
import type { ServiceId } from "./music/types.ts";
import type { ArtistRef } from "./route.ts";

export type AppContextValue = {
    user: User
    services: Service[]
    servicesReady: boolean
    searchServices: ServiceId[]
    files: UserFile[]
    currentTrack: Track
    currentTrackId: string | null
    onServicesChange: (services: Service[]) => void
    onToggleSearchService: (id: ServiceId, solo?: boolean) => void
    onFilesChange: (files: UserFile[]) => void
    onFileDeleted: (file: UserFile) => void
    onLogout: () => void
    onSearch: (query: string) => void
    onOpenSources: () => void
    onPlayTrack: (track: Track, queue: Track[], extend?: (count: number) => Track[]) => void
    onOpenArtist: (artist: ArtistRef) => void
    onStartTrackRadio: (track: Track) => void
}

export const AppContext = createContext<AppContextValue | null>(null);

export function useAppContext(): AppContextValue {
    const ctx = useContext(AppContext);
    if (!ctx) {
        throw new Error("useAppContext must be used inside AppProvider");
    }
    return ctx;
}
