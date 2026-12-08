import coverAtom from "./images/covers/cover-atom.svg";
import coverBarcode from "./images/covers/cover-barcode.svg";
import coverFlash from "./images/covers/cover-flash.svg";
import coverForest from "./images/covers/cover-forest.svg";
import coverGlobe from "./images/covers/cover-globe.svg";
import coverGradient from "./images/covers/cover-gradient.svg";
import coverIntersection from "./images/covers/cover-intersection.svg";
import coverLevel from "./images/covers/cover-level.svg";
import coverOrange from "./images/covers/cover-orange.svg";
import coverOrbit from "./images/covers/cover-orbit.svg";
import coverRings from "./images/covers/cover-rings.svg";
import coverSky from "./images/covers/cover-sky.svg";
import coverSun from "./images/covers/cover-sun.svg";
import coverSunset from "./images/covers/cover-sunset.svg";

export const coverTemplates = [
    coverAtom,
    coverBarcode,
    coverFlash,
    coverForest,
    coverGlobe,
    coverGradient,
    coverIntersection,
    coverLevel,
    coverOrange,
    coverOrbit,
    coverRings,
    coverSky,
    coverSun,
    coverSunset,
];

const TEMPLATE_PREFIX = "template:";

export function randomTemplate() {
    return Math.floor(Math.random() * coverTemplates.length);
}

export function templateKey(index: number) {
    return TEMPLATE_PREFIX + index;
}

export function coverUrl(cover: string | null | undefined) {
    if (cover && cover.startsWith(TEMPLATE_PREFIX)) {
        const index = Number(cover.slice(TEMPLATE_PREFIX.length));
        return coverTemplates[index] ?? coverTemplates[0];
    }
    return cover || undefined;
}

export function fallbackCover(id: number | string) {
    let sum = 0;
    const text = String(id);
    for (let i = 0; i < text.length; i++) {
        sum += text.charCodeAt(i);
    }
    return coverTemplates[sum % coverTemplates.length];
}

const SIZED_GOOGLE_IMAGE = /^(https:\/\/[^/]*(googleusercontent\.com|ggpht\.com)\/[^?#]*)=w\d+-h\d+[^/?#]*$/;

const SIZED_YANDEX_IMAGE = /^(https:\/\/[^/]*yandex\.net\/[^?#]*\/)\d{2,3}x\d{2,3}$/;

const SIZED_SPOTIFY_ALBUM_IMAGE = /^(https:\/\/i\.scdn\.co\/image\/ab67616d0000)(?:b273|1e02|4851)([0-9a-f]+)$/i;

const SIZED_SPOTIFY_ARTIST_IMAGE = /^(https:\/\/i\.scdn\.co\/image\/ab6761610000)(?:e5eb|5174|f178)([0-9a-f]+)$/i;

const SIZED_YT_IMAGE = /^(https:\/\/i\.ytimg\.com\/vi\/[^/?#]+\/)(?:maxresdefault|sddefault|hqdefault|mqdefault|default)\.jpg$/i;

export type CoverSize = "small" | "row" | "now-playing" | "card";

const GOOGLE_DIM: Record<CoverSize, number> = {
    small: 80,
    row: 160,
    "now-playing": 160,
    card: 600,
};

const YANDEX_DIM: Record<CoverSize, string> = {
    small: "100x100",
    row: "200x200",
    "now-playing": "200x200",
    card: "600x600",
};

const SPOTIFY_ALBUM_CODE: Record<CoverSize, string> = {
    small: "4851", // 64x64
    row: "4851", // 64x64 (rendered at 44x44)
    "now-playing": "1e02", // 300x300
    card: "1e02", // 300x300
};

const SPOTIFY_ARTIST_CODE: Record<CoverSize, string> = {
    small: "f178", // 160x160
    row: "f178", // 160x160
    "now-playing": "5174", // 320x320
    card: "5174", // 320x320
};

const YT_IMAGE_FILE: Record<CoverSize, string> = {
    small: "mqdefault.jpg", // 320x180
    row: "mqdefault.jpg", // 320x180
    "now-playing": "hqdefault.jpg", // 480x360
    card: "hqdefault.jpg", // 480x360
};

export function sizedCover(url: string, size: CoverSize): string;
export function sizedCover(url: string | undefined, size: CoverSize): string | undefined;
export function sizedCover(url: string | undefined, size: CoverSize) {
    if (!url) {
        return url;
    }
    const google = url.match(SIZED_GOOGLE_IMAGE);
    if (google) {
        const dim = GOOGLE_DIM[size];
        return `${google[1]}=w${dim}-h${dim}-l90-rj`;
    }
    const yandex = url.match(SIZED_YANDEX_IMAGE);
    if (yandex) {
        return yandex[1] + YANDEX_DIM[size];
    }
    const spotifyAlbum = url.match(SIZED_SPOTIFY_ALBUM_IMAGE);
    if (spotifyAlbum) {
        return spotifyAlbum[1] + SPOTIFY_ALBUM_CODE[size] + spotifyAlbum[2];
    }
    const spotifyArtist = url.match(SIZED_SPOTIFY_ARTIST_IMAGE);
    if (spotifyArtist) {
        return spotifyArtist[1] + SPOTIFY_ARTIST_CODE[size] + spotifyArtist[2];
    }
    const yt = url.match(SIZED_YT_IMAGE);
    if (yt) {
        return yt[1] + YT_IMAGE_FILE[size];
    }
    return url;
}

export function hiResCover(url: string): string;
export function hiResCover(url: string | undefined): string | undefined;
export function hiResCover(url: string | undefined) {
    return sizedCover(url, "card");
}
