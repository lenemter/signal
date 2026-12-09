import type { Track } from "./types.ts";
import type { ServiceId, TrackRef } from "./music/types.ts";

export function getTrackKey(track: Track) {
    return track.service && track.serviceId ? track.service + ":" + track.serviceId : track.id;
}

export function getTrackIdentity(track: Track) {
    const normalize = (text: string | undefined) => (text ?? "").toLowerCase().replace(/ё/g, "е").replace(/[^\p{L}\p{N}]+/gu, " ").trim();
    const title = normalize(track.title);
    return title ? normalize(track.artist) + "|" + title : getTrackKey(track);
}

export function trackFromSource(track: Track, code: string): Track | null {
    const index = track.sources.indexOf(code);
    const key = index >= 0 ? track.sourceKeys?.[index] : undefined;
    if (!key) {
        return null;
    }
    const split = key.indexOf(":");
    if (split <= 0) {
        return null;
    }
    const service = key.slice(0, split) as ServiceId;
    const serviceId = key.slice(split + 1);
    if (service === track.service && serviceId === track.serviceId) {
        return track;
    }
    const variant: Track = { ...track, service, serviceId, source: code };
    delete variant.audioUrl;
    delete variant.externalUrl;
    return variant;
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
