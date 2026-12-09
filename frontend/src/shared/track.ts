import type { Track } from "./types.ts";
import type { TrackRef } from "./music/types.ts";

export function getTrackKey(track: Track) {
    return track.service && track.serviceId ? track.service + ":" + track.serviceId : track.id;
}

export function snapshotTrack(track: Track): Track {
    const copy: Track = { ...track };
    delete copy.liked;
    delete copy.unavailable;
    if (track.service === "local") {
        delete copy.audioUrl;
    }
    return copy;
}

export function persistableCover(cover: string | undefined): string | undefined {
    return cover && !cover.startsWith("data:") && !cover.startsWith("blob:") ? cover : undefined;
}

export function toTrackRef(track: Track): TrackRef | null {
    if (!track.service || !track.serviceId) {
        return null;
    }
    return {
        service: track.service,
        service_id: track.serviceId,
        title: track.title,
        artist: track.artist,
        cover: persistableCover(track.cover),
        duration: track.duration,
    };
}
