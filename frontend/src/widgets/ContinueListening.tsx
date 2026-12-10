import { useEffect, useState } from "react";
import PlaylistCover from "../entities/PlaylistCover.tsx";
import { PlaylistCardSkeleton } from "../entities/Skeleton.tsx";
import type { LibraryPlaylist } from "../shared/usePlaylists.ts";
import { readHadContinuePlaylists, saveHadContinuePlaylists } from "../shared/continueListening.ts";
import SkeletonSwap from "../entities/SkeletonSwap.tsx";

type ContinueListeningProps = {
    playlists: LibraryPlaylist[]
    isLoading?: boolean
    onOpenPlaylist: (id: string) => void
    onOpenLibrary: () => void
}

function ContinueListening({ playlists, isLoading = false, onOpenPlaylist, onOpenLibrary }: ContinueListeningProps) {
    const [hadPlaylists] = useState(readHadContinuePlaylists);

    useEffect(() => {
        if (isLoading) {
            return;
        }
        saveHadContinuePlaylists(playlists.length > 0);
    }, [isLoading, playlists.length]);

    if (playlists.length === 0 && (!isLoading || !hadPlaylists)) {
        return null;
    }

    return (
        <section className="section">
            <div className="section-header">
                <h2>Продолжить слушать</h2>
                <button className="link-plain section-link" onClick={onOpenLibrary}>ВСЯ МЕДИАТЕКА →</button>
            </div>

            <SkeletonSwap
                className="cards"
                isLoading={isLoading}
                skeleton={Array.from({ length: 5 }, (_, index) => <PlaylistCardSkeleton key={index} index={index}/>)}
            >
                {playlists.map((playlist) => (
                        <button
                            key={playlist.id}
                            className={playlist.unavailable ? "playlist-card unavailable appear" : "playlist-card appear"}
                            onClick={() => onOpenPlaylist(playlist.id)}
                        >
                            <PlaylistCover key={playlist.id + (playlist.cover ?? "")} playlist={playlist} size="card"/>
                            <span className="playlist-card-title">{playlist.name}</span>
                            <span className="playlist-card-subtitle">{playlist.subtitle}</span>
                        </button>
                    ))}
            </SkeletonSwap>
        </section>
    )
}

export default ContinueListening
