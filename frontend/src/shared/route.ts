import type { ServiceId } from "./music/types.ts";

export type SearchFilter = "all" | "track" | "album" | "artist" | "playlist"

export type SearchCollectionRef = {
    kind: "album" | "playlist"
    service: ServiceId
    serviceId: string
}

export type ArtistRef = {
    service?: ServiceId
    serviceId?: string
    name: string
}

export type Route = {
    page: "home" | "search" | "library" | "artist"
    playlistId: string | null
    query: string
    searchFilter?: SearchFilter
    collection?: SearchCollectionRef | null
    artist?: ArtistRef | null
}

export const homeRoute: Route = {
    page: "home",
    playlistId: null,
    query: "",
    searchFilter: "all",
    collection: null,
    artist: null,
};

const VALID_FILTERS = new Set<SearchFilter>(["all", "track", "album", "artist", "playlist"]);

export function routeToHash(route: Route) {
    if (route.page === "artist" && route.artist) {
        let hash = route.artist.service && route.artist.serviceId
            ? "#/artist/" + encodeURIComponent(route.artist.service) + "/" + encodeURIComponent(route.artist.serviceId)
            : "#/artist/by-name";
        if (route.collection) {
            hash += "/" + route.collection.kind + "/" + encodeURIComponent(route.collection.service) + "/" + encodeURIComponent(route.collection.serviceId);
        }
        if (route.artist.name) {
            hash += "?name=" + encodeURIComponent(route.artist.name);
        }
        return hash;
    }

    const base = route.playlistId
        ? "#/playlist/" + encodeURIComponent(route.playlistId)
        : route.page === "library" ? "#/library" : "#/";
    if (route.query) {
        let hash = base + (base.endsWith("/") ? "" : "/") + "search/" + encodeURIComponent(route.query);
        if (route.collection) {
            hash += "/" + route.collection.kind + "/" + encodeURIComponent(route.collection.service) + "/" + encodeURIComponent(route.collection.serviceId);
        }
        if (route.searchFilter && route.searchFilter !== "all") {
            hash += "?filter=" + encodeURIComponent(route.searchFilter);
        }
        return hash;
    }
    return base;
}

export function parseHash(hash: string): Route {
    const [pathPart, queryPart = ""] = hash.split("?");
    const parts = pathPart.replace(/^#\/?/, "").split("/").filter(Boolean);
    const route: Route = { ...homeRoute };
    const params = queryPart ? new URLSearchParams(queryPart) : null;
    let index = 0;

    if (parts[index] === "artist") {
        const artistName = params?.get("name") ?? "";
        if (parts[index + 1] === "by-name") {
            if (artistName) {
                route.page = "artist";
                route.artist = { name: artistName };
                index += 2;
            }
        } else if (parts[index + 1] && parts[index + 2]) {
            route.page = "artist";
            route.artist = {
                service: safeDecode(parts[index + 1]) as ServiceId,
                serviceId: safeDecode(parts[index + 2]),
                name: artistName,
            };
            index += 3;
        }
        if (route.page === "artist") {
            const maybeKind = parts[index];
            if ((maybeKind === "album" || maybeKind === "playlist") && parts[index + 1] && parts[index + 2]) {
                route.collection = {
                    kind: maybeKind,
                    service: safeDecode(parts[index + 1]) as ServiceId,
                    serviceId: parts.slice(index + 2).map(safeDecode).join("/"),
                };
            }
            return route;
        }
    }

    if (parts[index] === "library") {
        route.page = "library";
        index += 1;
    } else if (parts[index] === "playlist" && parts[index + 1]) {
        route.page = "library";
        route.playlistId = safeDecode(parts[index + 1]);
        index += 2;
    } else if (parts[index] === "search" && parts[index + 1]) {
        route.page = "search";
    }
    if (parts[index] === "search" && parts[index + 1]) {
        const maybeKind = parts[index + 2];
        if ((maybeKind === "album" || maybeKind === "playlist") && parts[index + 3] && parts[index + 4]) {
            route.query = safeDecode(parts[index + 1]);
            route.collection = {
                kind: maybeKind,
                service: safeDecode(parts[index + 3]) as ServiceId,
                serviceId: parts.slice(index + 4).map(safeDecode).join("/"),
            };
        } else {
            route.query = safeDecode(parts.slice(index + 1).join("/"));
        }
        const rawFilter = params?.get("filter") as SearchFilter | null;
        if (rawFilter && VALID_FILTERS.has(rawFilter)) {
            route.searchFilter = rawFilter;
        }
    }
    return route;
}

export function normalizeHash(hash: string): string {
    return routeToHash(parseHash(hash));
}

export function routesEqual(a: Route, b: Route): boolean {
    return routeToHash(a) === routeToHash(b);
}

function safeDecode(text: string) {
    try {
        return decodeURIComponent(text);
    } catch {
        return text;
    }
}
