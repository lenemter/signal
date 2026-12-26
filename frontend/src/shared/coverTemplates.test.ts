import { describe, expect, it } from "vitest";
import { coverTemplates, coverUrl, fallbackCover, hiResCover, sizedCover, templateKey } from "./coverTemplates.ts";

describe("coverTemplates", () => {
    it("resolves template keys and falls back to the first template on out-of-range index", () => {
        expect(templateKey(2)).toBe("template:2");
        expect(coverUrl(templateKey(2))).toBe(coverTemplates[2]);
        expect(coverUrl("template:999")).toBe(coverTemplates[0]);
        expect(coverUrl("https://example.com/a.jpg")).toBe("https://example.com/a.jpg");
        expect(coverUrl(null)).toBeUndefined();
        expect(coverUrl("")).toBeUndefined();
    });

    it("picks deterministic fallback covers based on id characters", () => {
        const first = fallbackCover("track-1");
        expect(fallbackCover("track-1")).toBe(first);
        expect(coverTemplates).toContain(first);
    });
});

describe("sizedCover", () => {
    it("rewrites Google image dimensions", () => {
        const url = "https://lh3.googleusercontent.com/abc123=w120-h120-l90-rj";
        expect(sizedCover(url, "small")).toBe("https://lh3.googleusercontent.com/abc123=w80-h80-l90-rj");
        expect(sizedCover(url, "row")).toBe("https://lh3.googleusercontent.com/abc123=w160-h160-l90-rj");
        expect(sizedCover(url, "card")).toBe("https://lh3.googleusercontent.com/abc123=w600-h600-l90-rj");
    });

    it("rewrites Yandex image dimensions", () => {
        const url = "https://avatars.yandex.net/get-music-content/1/2/200x200";
        expect(sizedCover(url, "small")).toBe("https://avatars.yandex.net/get-music-content/1/2/100x100");
        expect(sizedCover(url, "card")).toBe("https://avatars.yandex.net/get-music-content/1/2/600x600");
    });

    it("rewrites Spotify album and artist image size codes", () => {
        const album = "https://i.scdn.co/image/ab67616d0000b273abcdef01";
        expect(sizedCover(album, "row")).toBe("https://i.scdn.co/image/ab67616d00004851abcdef01");
        expect(sizedCover(album, "now-playing")).toBe("https://i.scdn.co/image/ab67616d00001e02abcdef01");

        const artist = "https://i.scdn.co/image/ab6761610000e5ebabcdef01";
        expect(sizedCover(artist, "small")).toBe("https://i.scdn.co/image/ab6761610000f178abcdef01");
        expect(hiResCover(artist)).toBe("https://i.scdn.co/image/ab67616100005174abcdef01");
    });

    it("rewrites YouTube thumbnail filenames and leaves unknown urls untouched", () => {
        const yt = "https://i.ytimg.com/vi/xyz123/maxresdefault.jpg";
        expect(sizedCover(yt, "row")).toBe("https://i.ytimg.com/vi/xyz123/mqdefault.jpg");
        expect(sizedCover(yt, "card")).toBe("https://i.ytimg.com/vi/xyz123/hqdefault.jpg");

        const custom = "https://example.com/cover.png";
        expect(sizedCover(custom, "card")).toBe(custom);
        expect(sizedCover(undefined, "card")).toBeUndefined();
    });
});
