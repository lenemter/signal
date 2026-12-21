import { useState } from "react";
import Grain from "./Grain.tsx";
import { formatTime, trackCount } from "../shared/format.ts";
import type { LibraryPlaylist } from "../shared/usePlaylists.ts";
import HeartFilledIcon from "../shared/icons/heart-filled.svg?react";
import { EyeOffIcon } from "./EyeIcons.tsx";
import { NoteIcon } from "./Skeleton.tsx";
import { sizedCover, type CoverSize } from "../shared/coverTemplates.ts";

type PlaylistCoverProps = {
    playlist: LibraryPlaylist
    size: "small" | "card"
}

function getStarPoints() {
    const points: string[] = [];
    for (let i = 0; i < 16; i++) {
        const angle = (Math.PI / 8) * i - Math.PI / 2;
        const radius = i % 2 === 0 ? (i % 4 === 0 ? 50 : 34) : 3.5;
        points.push((50 + radius * Math.cos(angle)).toFixed(2) + "," + (50 + radius * Math.sin(angle)).toFixed(2));
    }
    return points.join(" ");
}

const starPoints = getStarPoints();

function GeneratedCover({ playlist, size }: PlaylistCoverProps) {
    const showMeta = playlist.tracks !== null || playlist.tracksCount > 0;
    const meta = playlist.duration > 0
        ? trackCount(playlist.tracksCount).toUpperCase() + " · " + formatTime(playlist.duration)
        : trackCount(playlist.tracksCount).toUpperCase();

    return (
        <span className="playlist-generated">
            {size === "card" && showMeta && <span className="playlist-generated-meta">{meta}</span>}
            {playlist.kind === "liked" ? (
                <HeartFilledIcon className="playlist-generated-mark heart"/>
            ) : (
                <svg className="playlist-generated-mark" viewBox="0 0 100 100" aria-hidden="true">
                    <polygon points={starPoints} fill="currentColor"/>
                </svg>
            )}
            {size === "card" && <span className="playlist-generated-name">{playlist.name}</span>}
        </span>
    )
}

function CollageTile({ cover, size }: { cover: string; size: CoverSize }) {
    const preferred = sizedCover(cover, size);
    const [useOriginal, setUseOriginal] = useState(false);
    const src = useOriginal ? cover : preferred;

    return (
        <img
            src={src}
            alt=""
            loading="lazy"
            decoding="async"
            onError={() => {
                if (!useOriginal && preferred !== cover) {
                    setUseOriginal(true);
                }
            }}
        />
    );
}

function PlaylistCover({ playlist, size }: PlaylistCoverProps) {
    const [loadedUrl, setLoadedUrl] = useState<string | null>(null);
    const [failedUrls, setFailedUrls] = useState<string[]>([]);
    const [fadingUrl, setFadingUrl] = useState<string | null>(null);
    const classes = ["playlist-cover", size];
    if (playlist.unavailable) {
        classes.push("unavailable");
    }

    if (playlist.hidden && size === "card") {
        return (
            <span className="playlist-cover card playlist-hidden-cover">
                <EyeOffIcon size={40}/>
            </span>
        );
    }

    const preferredCover = playlist.cover ? sizedCover(playlist.cover, size) : undefined;
    const coverCandidates = [
        preferredCover,
        preferredCover !== playlist.cover ? playlist.cover : undefined,
    ].filter((item): item is string => Boolean(item));
    const activeCover = coverCandidates.find((item) => !failedUrls.includes(item));
    const isLoaded = activeCover !== undefined && loadedUrl === activeCover;

    let content;
    if (activeCover) {
        if (!isLoaded || fadingUrl === activeCover) {
            classes.push("sk", "loading");
        }
        content = (
            <>
                {!isLoaded && <span className="playlist-loading"><NoteIcon size={size === "card" ? 44 : 14}/></span>}
                <img
                    key={activeCover}
                    src={activeCover}
                    alt=""
                    loading="lazy"
                    decoding="async"
                    className={isLoaded ? (fadingUrl === activeCover ? "cover-fade" : "") : "hidden"}
                    ref={(img) => {
                        if (img && img.complete && img.naturalWidth > 0 && loadedUrl !== activeCover) {
                            setLoadedUrl(activeCover);
                        }
                    }}
                    onLoad={() => {
                        if (loadedUrl !== activeCover) {
                            setLoadedUrl(activeCover);
                            setFadingUrl(activeCover);
                        }
                    }}
                    onAnimationEnd={() => setFadingUrl(null)}
                    onError={() => setFailedUrls((prev) => [...prev, activeCover])}
                />
            </>
        );
    } else if (playlist.covers.length > 0) {
        const tiles = playlist.covers.slice(0, 4);
        const tileSize: CoverSize = tiles.length > 1 ? (size === "small" ? "small" : "row") : size;
        content = (
            <span className={"playlist-collage tiles-" + tiles.length}>
                {tiles.map((cover) => (
                    <CollageTile key={cover} cover={cover} size={tileSize}/>
                ))}
            </span>
        );
    } else {
        content = <GeneratedCover playlist={playlist} size={size}/>;
    }

    return (
        <span className={classes.join(" ")}>
            {content}
            <Grain/>
            {playlist.unavailable && size === "card" && (
                <span className="playlist-unavailable">
                    НЕДОСТУПНО<br/>ПОДКЛЮЧИТЕ {playlist.unavailable.toUpperCase()}
                </span>
            )}
        </span>
    )
}

export default PlaylistCover
