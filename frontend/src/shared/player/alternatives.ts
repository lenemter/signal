import { searchMusic } from "../api.ts";
import { trackFromRead } from "../music/convert.ts";
import type { Track } from "../types.ts";

const MAX_ALTERNATIVES = 3;
const VARIANT_WORDS = ["live", "cover", "remix", "karaoke", "instrumental", "acoustic", "sped up", "slowed", "nightcore", "кавер", "ремикс", "минус"];

function normalize(text: string) {
    return text
        .toLowerCase()
        .replace(/ё/g, "е")
        .replace(/\(.*?\)|\[.*?\]/g, " ")
        .replace(/\b(feat|ft|prod)\b.*$/g, " ")
        .replace(/[^\p{L}\p{N}]+/gu, " ")
        .trim();
}

function variantsOf(text: string) {
    const lower = text.toLowerCase();
    return VARIANT_WORDS.filter((word) => lower.includes(word));
}

function sameSource(a: Track, b: Track) {
    return a.service === b.service && a.serviceId === b.serviceId;
}

function score(original: Track, candidate: Track) {
    const title = normalize(original.title);
    const artist = normalize(original.artists?.[0] ?? original.artist);
    if (!title) {
        return null;
    }
    const haystack = normalize(`${candidate.artist} ${candidate.title}`);
    if (!haystack.includes(title) || (artist && !haystack.includes(artist))) {
        return null;
    }
    const originalVariants = variantsOf(original.title);
    const extraVariants = variantsOf(candidate.title).filter((word) => !originalVariants.includes(word));
    if (extraVariants.length > 0) {
        return null;
    }
    if (original.duration > 0 && candidate.duration > 0) {
        const diff = Math.abs(original.duration - candidate.duration);
        if (diff > Math.max(15, original.duration * 0.08)) {
            return null;
        }
        return diff;
    }
    return 30;
}

export async function findAlternatives(track: Track): Promise<Track[]> {
    const artist = track.artists?.[0] ?? track.artist;
    if (!track.title || track.service === "local") {
        return [];
    }
    const response = await searchMusic({ query: `${artist} ${track.title}`.trim(), types: ["track"], limit: 10 });
    return response.tracks
        .map(trackFromRead)
        .filter((candidate) => candidate.service && candidate.serviceId && !sameSource(candidate, track))
        .map((candidate) => ({ candidate, value: score(track, candidate) }))
        .filter((item): item is { candidate: Track, value: number } => item.value !== null)
        .sort((a, b) => Number(a.candidate.service === track.service) - Number(b.candidate.service === track.service) || a.value - b.value)
        .slice(0, MAX_ALTERNATIVES)
        .map((item) => item.candidate);
}
