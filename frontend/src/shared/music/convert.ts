import type { Track, UserFile } from "../types.ts";
import type { TrackRead } from "./types.ts";
import { getServiceName } from "./services.ts";
import { coverUrl, fallbackCover } from "../coverTemplates.ts";
import { isLikeHidden, isTrackLiked } from "../favorites.ts";

function getArtist(item: TrackRead) {
    if (item.artist && item.artist.trim() !== "") {
        return item.artist;
    }
    if (item.service === "youtube" && item.title.includes(" - ")) {
        return item.title.split(" - ")[0].trim();
    }
    return getServiceName(item.service);
}

export function trackFromRead(item: TrackRead): Track {
    const cover = coverUrl(item.cover);

    return {
        id: item.track_key ?? item.service + ":" + item.service_id,
        title: item.title,
        artist: getArtist(item),
        artists: item.artists && item.artists.length > 0 ? item.artists : undefined,
        artistIds: item.artist_ids && item.artist_ids.length > 0 ? item.artist_ids : undefined,
        cover: cover || fallbackCover(item.service_id),
        duration: item.duration,
        sources: item.sources.length > 0 ? item.sources : [item.source],
        sourceKeys: item.source_keys && item.source_keys.length > 0 ? item.source_keys : undefined,
        source: item.source,
        edited: item.edited,
        liked: (item.liked && !isLikeHidden(item.service, item.service_id)) || isTrackLiked(item.service, item.service_id),
        service: item.service,
        serviceId: item.service_id,
        audioUrl: item.direct_audio_url ?? undefined,
        externalUrl: item.external_url ?? undefined,
    };
}

export function trackFromFile(file: UserFile): Track {
    return {
        id: "local:" + file.id,
        title: file.name,
        artist: file.artist,
        cover: file.cover || fallbackCover(file.id),
        duration: file.duration,
        sources: ["ФАЙЛ"],
        source: "ФАЙЛ",
        edited: file.isEdited,
        liked: isTrackLiked("local", String(file.id)),
        service: "local",
        serviceId: String(file.id),
        audioUrl: file.audioUrl,
    };
}
