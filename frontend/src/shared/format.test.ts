import { describe, expect, it } from "vitest";
import { formatLongTime, formatTime, plural, trackCount } from "./format.ts";

describe("formatTime", () => {
    it("formats seconds with leading zero when needed", () => {
        expect(formatTime(0)).toBe("0:00");
        expect(formatTime(5)).toBe("0:05");
        expect(formatTime(60)).toBe("1:00");
        expect(formatTime(69)).toBe("1:09");
        expect(formatTime(185)).toBe("3:05");
        expect(formatTime(3725)).toBe("62:05");
    });
});

describe("plural", () => {
    it("handles Russian singular, few, many, and teen exceptions", () => {
        expect(plural(1, "трек", "трека", "треков")).toBe("трек");
        expect(plural(21, "трек", "трека", "треков")).toBe("трек");
        expect(plural(2, "трек", "трека", "треков")).toBe("трека");
        expect(plural(4, "трек", "трека", "треков")).toBe("трека");
        expect(plural(24, "трек", "трека", "треков")).toBe("трека");
        expect(plural(0, "трек", "трека", "треков")).toBe("треков");
        expect(plural(5, "трек", "трека", "треков")).toBe("треков");
        expect(plural(11, "трек", "трека", "треков")).toBe("треков");
        expect(plural(12, "трек", "трека", "треков")).toBe("треков");
        expect(plural(14, "трек", "трека", "треков")).toBe("треков");
        expect(plural(111, "трек", "трека", "треков")).toBe("треков");
    });
});

describe("trackCount", () => {
    it("combines count with pluralized label", () => {
        expect(trackCount(0)).toBe("0 треков");
        expect(trackCount(1)).toBe("1 трек");
        expect(trackCount(3)).toBe("3 трека");
        expect(trackCount(12)).toBe("12 треков");
    });
});

describe("formatLongTime", () => {
    it("omits hours when under 60 minutes and includes them otherwise", () => {
        expect(formatLongTime(0)).toBe("0 мин");
        expect(formatLongTime(45)).toBe("45 мин");
        expect(formatLongTime(60)).toBe("1 ч 0 мин");
        expect(formatLongTime(135)).toBe("2 ч 15 мин");
    });
});
