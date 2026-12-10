import { memo } from "react";
import Cover from "./Cover.tsx";
import { useAppContext } from "../shared/AppContext.tsx";
import { fallbackCover } from "../shared/coverTemplates.ts";
import { formatTime } from "../shared/format.ts";
import { playedDuration } from "../shared/player/trims.ts";
import type { Service, Track } from "../shared/types.ts";
import { getServiceName } from "../shared/music/services.ts";
import { setTrackLiked, useIsTrackLiked } from "../shared/favorites.ts";
import { openAddToPlaylist } from "../shared/playlists.ts";
import { trackFromSource } from "../shared/track.ts";
import PlusIcon from "../shared/icons/plus.svg?react";
import RadioIcon from "../shared/icons/radio.svg?react";
import CloseIcon from "../shared/icons/close.svg?react";
import EditorIcon from "../shared/icons/editor.svg?react";
import HeartIcon from "../shared/icons/heart.svg?react";
import HeartFilledIcon from "../shared/icons/heart-filled.svg?react";
import Equalizer from "./Equalizer.tsx";

type TrackRowProps = {
    track: Track
    number: number
    isPlaying: boolean
    services: Service[]
    onPlay: (track: Track) => void
    onRemove?: (track: Track) => void
    removeTitle?: string
    onUnavailableClick?: (track: Track) => void
}

function TrackRow({ track, number, isPlaying, services, onPlay, onRemove, removeTitle = "Убрать из плейлиста", onUnavailableClick }: TrackRowProps) {
    const { onOpenArtist, onStartTrackRadio, currentTrack } = useAppContext();
    const playingSource = isPlaying ? currentTrack?.source : undefined;
    const isLiked = useIsTrackLiked(track);

    const artistNames = track.artists && track.artists.length > 1
        ? track.artists
        : (!track.artistIds || track.artistIds.length === 0) && track.artist.includes(",")
            ? track.artist.split(/\s*,\s*/).filter(Boolean)
            : track.artists && track.artists.length > 0
                ? track.artists
                : [track.artist];

    function getTagTitle(code: string) {
        const service = services.find((item) => item.code === code);
        return service ? service.name : getServiceName(code);
    }

    return (
        <li
            className={track.unavailable ? "track unavailable" : isPlaying ? "track playing" : "track"}
            title={track.unavailable ? track.unavailable + " отключён — подключите его в «Источниках», чтобы слушать" : undefined}
            onClick={() => (track.unavailable ? onUnavailableClick?.(track) : onPlay(track))}
        >
            {isPlaying ? (
                <Equalizer/>
            ) : (
                <span className="track-number">{number < 10 ? "0" + number : number}</span>
            )}

            <Cover src={track.cover} size="row" fallback={fallbackCover(track.id)}/>

            <span className="track-info">
                <span className="track-title" title={track.title}>{track.title}</span>
                <span className="track-artist">
                    <span className="track-artist-names">
                        {artistNames.map((name, idx) => (
                            <span key={name + idx}>
                                {idx > 0 && ", "}
                                <button
                                    type="button"
                                    className="link-plain track-artist-link"
                                    onClick={(event) => {
                                        event.stopPropagation();
                                        onOpenArtist({
                                            service: track.service !== "vk" && track.service !== "local" ? track.service : undefined,
                                            serviceId: track.service !== "vk" && track.service !== "local" ? track.artistIds?.[idx] : undefined,
                                            name,
                                        });
                                    }}
                                >
                                    {name}
                                </button>
                            </span>
                        ))}
                    </span>
                    {track.edited && <span style={{color: "var(--accent)"}} title="С вашими правками"><EditorIcon width={12} height={12}/></span>}
                </span>
            </span>

            {track.unavailable && (
                <span className="track-unavailable">НЕДОСТУПНО · ПОДКЛЮЧИТЕ СЕРВИС {track.unavailable.toUpperCase()}</span>
            )}

            <span className="tags">
                {track.sources.map((source) => {
                    const variant = track.unavailable ? null : trackFromSource(track, source);
                    const className = source === (playingSource ?? (isPlaying ? track.source : undefined)) ? "tag active" : "tag";
                    if (!variant) {
                        return (
                            <span key={source} className={className} title={getTagTitle(source)}>
                                {source}
                            </span>
                        );
                    }
                    return (
                        <button
                            key={source}
                            type="button"
                            className={className + " tag-button"}
                            title={"Включить из " + getTagTitle(source)}
                            onClick={(event) => {
                                event.stopPropagation();
                                onPlay(variant);
                            }}
                        >
                            {source}
                        </button>
                    );
                })}
            </span>

            <span className="mono track-time">{formatTime(playedDuration(track, track.duration))}</span>

            {!track.unavailable && track.service && track.serviceId && (
                <button
                    className="icon-button"
                    title="Радио по треку"
                    onClick={(event) => {
                        event.stopPropagation();
                        onStartTrackRadio(track);
                    }}
                >
                    <RadioIcon width={18} height={18}/>
                </button>
            )}

            <button
                className="icon-button"
                title="Добавить в плейлист"
                onClick={(event) => {
                    event.stopPropagation();
                    openAddToPlaylist(track);
                }}
            >
                <PlusIcon width={18} height={18}/>
            </button>

            <button
                className={isLiked ? "icon-button liked" : "icon-button"}
                title={isLiked ? "Убрать из избранного" : "В избранное"}
                onClick={(event) => {
                    event.stopPropagation();
                    setTrackLiked(track, !isLiked).catch(() => {});
                }}
            >
                {isLiked ? <HeartFilledIcon/> : <HeartIcon/>}
            </button>

            {onRemove && (
                <button
                    className="icon-button file-delete"
                    title={removeTitle}
                    onClick={(event) => {
                        event.stopPropagation();
                        onRemove(track);
                    }}
                >
                    <CloseIcon width={16} height={16}/>
                </button>
            )}
        </li>
    )
}

export default memo(TrackRow)
