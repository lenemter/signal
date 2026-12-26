import { describe, expect, it } from "vitest";
import { parseBrowserHeaders, validateBrowserHeaders } from "./youtubeHeaders.ts";

describe("parseBrowserHeaders", () => {
    it("parses single-line headers, skips HTTP line/pseudo-headers/hop headers, and defaults authuser", () => {
        const raw = [
            "POST /youtubei/v1/browse HTTP/2",
            ":authority: music.youtube.com",
            "Host: music.youtube.com",
            "Content-Length: 123",
            "Accept-Encoding: gzip",
            "Connection: keep-alive",
            "Priority: u=1, i",
            "Cookie: __Secure-3PAPISID=abc",
            "Authorization: SAPISIDHASH 123_xyz",
            "X-Custom: value:with:colons",
        ].join("\n");

        expect(parseBrowserHeaders(raw)).toEqual({
            cookie: "__Secure-3PAPISID=abc",
            authorization: "SAPISIDHASH 123_xyz",
            "x-custom": "value:with:colons",
            "x-goog-authuser": "0",
        });
    });

    it("parses multiline DevTools headers and preserves explicit x-goog-authuser", () => {
        const raw = [
            "cookie:",
            "__Secure-3PAPISID=token",
            "authorization",
            "SAPISIDHASH 456_def",
            "x-goog-authuser: 2",
        ].join("\r\n");

        expect(parseBrowserHeaders(raw)).toEqual({
            cookie: "__Secure-3PAPISID=token",
            authorization: "SAPISIDHASH 456_def",
            "x-goog-authuser": "2",
        });
    });
});

describe("validateBrowserHeaders", () => {
    it("returns localized errors when required fields are missing", () => {
        expect(validateBrowserHeaders({})).toContain("cookie");
        expect(validateBrowserHeaders({ cookie: "SID=1" })).toContain("cookie");
        expect(validateBrowserHeaders({ cookie: "__Secure-3PAPISID=1" })).toContain("authorization");
    });

    it("returns null for valid headers", () => {
        expect(validateBrowserHeaders({
            cookie: "__Secure-3PAPISID=1",
            authorization: "SAPISIDHASH 123_abc",
        })).toBeNull();
    });
});
