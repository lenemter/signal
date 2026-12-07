import type { ServiceId } from "./music/types.ts";

export type SearchFilter = "all" | "track" | "album" | "playlist"

export type SearchCollectionRef = {
    kind: "album" | "playlist"
    service: ServiceId
    serviceId: string
}

export type Route = {
    page: "home" | "search" | "library"
    playlistId: string | null
    query: string
    searchFilter?: SearchFilter
    collection?: SearchCollectionRef | null
}

export const homeRoute: Route = {
    page: "home",
    playlistId: null,
    query: "",
    searchFilter: "all",
    collection: null,
};

const VALID_FILTERS = new Set<SearchFilter>(["all", "track", "album", "playlist"]);

export function routeToHash(route: Route) {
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
    let index = 0;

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
        if (queryPart) {
            const params = new URLSearchParams(queryPart);
            const rawFilter = params.get("filter") as SearchFilter | null;
            if (rawFilter && VALID_FILTERS.has(rawFilter)) {
                route.searchFilter = rawFilter;
            }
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
