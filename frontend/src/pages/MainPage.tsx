import { Suspense } from "react";
import Header from "../widgets/Header.tsx";
import WaveOfDay from "../widgets/WaveOfDay.tsx";
import ContinueListening from "../widgets/ContinueListening.tsx";
import RecentTracks from "../widgets/RecentTracks.tsx";
import OwnMusic from "../widgets/OwnMusic.tsx";
import type { Track } from "../shared/types.ts";
import type { DailyWave, LibraryPlaylist } from "../shared/usePlaylists.ts";
import type { SearchCollectionRef, SearchFilter } from "../shared/route.ts";
import { trackFromFile } from "../shared/music/convert.ts";
import { useAppContext } from "../shared/AppContext.tsx";
import { SearchResults } from "../shared/lazyViews.ts";

type MainPageProps = {
    wave: DailyWave
    recentTracks: Track[]
    continuePlaylists: LibraryPlaylist[]
    isLoadingContinue?: boolean
    searchQuery: string
    searchFilter?: SearchFilter
    onSearchFilterChange?: (filter: SearchFilter) => void
    searchCollection?: SearchCollectionRef | null
    onOpenSearchCollection?: (collection: SearchCollectionRef | null) => void
    onOpenPlaylist: (id: string) => void
    onPlayWave: (seed: string) => void
    onRemoveRecent?: (track: Track) => void
    onOpenLibrary: () => void
}

function MainPage({ wave, recentTracks, continuePlaylists, isLoadingContinue = false, searchQuery, searchFilter = "all", onSearchFilterChange, searchCollection = null, onOpenSearchCollection, onOpenPlaylist, onPlayWave, onRemoveRecent, onOpenLibrary }: MainPageProps) {
    const {
        user,
        services,
        searchServices,
        files,
        currentTrack,
        currentTrackId,
        onPlayTrack: onPlay,
        onLogout,
        onSearch,
        onOpenSources,
        onServicesChange,
        onFilesChange,
        onFileDeleted,
    } = useAppContext();
    const playingFileId = currentTrack.service === "local" ? Number(currentTrack.serviceId) : null;
    const enabledKey = searchServices.join(",");

    if (searchQuery !== "") {
        return (
            <main className="main">
                <Header user={user} services={services} searchQuery={searchQuery} onLogout={onLogout} onSearch={onSearch} onServicesChange={onServicesChange}/>
                <Suspense fallback={null}>
                <SearchResults
                    key={searchQuery + "|" + enabledKey}
                    query={searchQuery}
                    filter={searchFilter}
                    onFilterChange={onSearchFilterChange}
                    selectedCollectionRef={searchCollection}
                    onSelectCollection={(col) => onOpenSearchCollection?.(col)}
                    currentTrack={currentTrack}
                    services={services}
                    searchServices={searchServices}
                    files={files}
                    onPlay={onPlay}
                    onClose={() => onSearch("")}
                    onOpenSources={onOpenSources}
                />
                </Suspense>
            </main>
        )
    }

    return (
        <main className="main">
            <Header user={user} services={services} onLogout={onLogout} onSearch={onSearch} onServicesChange={onServicesChange}/>
            <WaveOfDay wave={wave} onPlayWave={onPlayWave}/>
            <ContinueListening playlists={continuePlaylists} isLoading={isLoadingContinue} onOpenPlaylist={onOpenPlaylist} onOpenLibrary={onOpenLibrary}/>

            <div className="bottom-row">
                <RecentTracks
                    tracks={recentTracks}
                    currentTrackId={currentTrackId}
                    services={services}
                    onPlay={onPlay}
                    onRemove={onRemoveRecent}
                    onOpenSources={onOpenSources}
                />
                <OwnMusic
                    files={files}
                    playingFileId={playingFileId}
                    onFilesChange={onFilesChange}
                    onPlay={(file) => onPlay(trackFromFile(file), files.map(trackFromFile))}
                    onDeleted={onFileDeleted}
                    onOpenLibrary={onOpenLibrary}
                />
            </div>
        </main>
    )
}

export default MainPage
