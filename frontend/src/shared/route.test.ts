import { describe, expect, it } from "vitest";
import { homeRoute, normalizeHash, parseHash, routesEqual, routeToHash, type Route } from "./route.ts";

describe("route hash serialization", () => {
    it("parses empty and root hashes as home route", () => {
        expect(parseHash("")).toEqual(homeRoute);
        expect(parseHash("#")).toEqual(homeRoute);
        expect(parseHash("#/")).toEqual(homeRoute);
        expect(routeToHash(homeRoute)).toBe("#/");
    });

    it("handles library and playlist routes", () => {
        const library: Route = { ...homeRoute, page: "library" };
        expect(routeToHash(library)).toBe("#/library");
        expect(parseHash("#/library")).toEqual(library);

        const playlist: Route = { ...homeRoute, page: "library", playlistId: "pl/123" };
        expect(routeToHash(playlist)).toBe("#/playlist/pl%2F123");
        expect(parseHash("#/playlist/pl%2F123")).toEqual(playlist);
    });

    it("handles search routes with query, filter, and collection", () => {
        const search: Route = { ...homeRoute, page: "search", query: "rock & roll", searchFilter: "album" };
        expect(routeToHash(search)).toBe("#/search/rock%20%26%20roll?filter=album");
        expect(parseHash("#/search/rock%20%26%20roll?filter=album")).toEqual(search);

        const defaultFilter: Route = { ...homeRoute, page: "search", query: "jazz", searchFilter: "all" };
        expect(routeToHash(defaultFilter)).toBe("#/search/jazz");
        expect(parseHash("#/search/jazz?filter=invalid")).toEqual(defaultFilter);

        const withCollection: Route = {
            ...homeRoute,
            page: "library",
            playlistId: "mine",
            query: "beats",
            collection: { kind: "album", service: "spotify", serviceId: "alb/1" },
            searchFilter: "track",
        };
        const hash = routeToHash(withCollection);
        expect(hash).toBe("#/playlist/mine/search/beats/album/spotify/alb%2F1?filter=track");
        expect(parseHash(hash)).toEqual(withCollection);
    });

    it("handles artist routes by service id and by name", () => {
        const byService: Route = {
            ...homeRoute,
            page: "artist",
            artist: { service: "yandex", serviceId: "42", name: "Кино" },
            collection: { kind: "album", service: "yandex", serviceId: "a/b" },
        };
        const hash = routeToHash(byService);
        expect(hash).toBe("#/artist/yandex/42/album/yandex/a%2Fb?name=%D0%9A%D0%B8%D0%BD%D0%BE");
        expect(parseHash(hash)).toEqual(byService);

        const byName: Route = {
            ...homeRoute,
            page: "artist",
            artist: { name: "Daft Punk" },
        };
        expect(routeToHash(byName)).toBe("#/artist/by-name?name=Daft%20Punk");
        expect(parseHash("#/artist/by-name?name=Daft%20Punk")).toEqual(byName);
    });

    it("falls back to home when by-name artist has no name or decoding fails", () => {
        expect(parseHash("#/artist/by-name")).toEqual(homeRoute);
        expect(parseHash("#/search/%E0%A4%A")).toMatchObject({ page: "search", query: "%E0%A4%A" });
    });

    it("normalizes hashes and compares routes structurally", () => {
        expect(normalizeHash("#/search/hello?filter=all")).toBe("#/search/hello");
        expect(routesEqual(
            { ...homeRoute, page: "search", query: "hello" },
            { ...homeRoute, page: "search", query: "hello", searchFilter: "all" },
        )).toBe(true);
        expect(routesEqual(homeRoute, { ...homeRoute, page: "library" })).toBe(false);
    });
});
