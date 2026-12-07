import type { ServiceId } from "./music/types.ts";

export type SearchCollectionRef = {
    kind: "album" | "playlist"
    service: ServiceId
    serviceId: string
}

export type Route = {
    page: "home" | "search" | "library"
    playlistId: string | null
    query: string
    collection?: SearchCollectionRef | null
}

export const homeRoute: Route = { page: "home", playlistId: null, query: "", collection: null };

export function routeToHash(route: Route) {
    const base = route.playlistId
        ? "#/playlist/" + encodeURIComponent(route.playlistId)
        : route.page === "library" ? "#/library" : "#/";
    if (route.query) {
        let hash = base + (base.endsWith("/") ? "" : "/") + "search/" + encodeURIComponent(route.query);
        if (route.collection && !route.playlistId) {
            hash += "/" + route.collection.kind + "/" + encodeURIComponent(route.collection.service) + "/" + encodeURIComponent(route.collection.serviceId);
        }
        return hash;
    }
    if (route.page === "search" && !route.playlistId) {
        return "#/search";
    }
    return base;
}

export function parseHash(hash: string): Route {
    const parts = hash.replace(/^#\/?/, "").split("/").filter(Boolean);
    const route: Route = { ...homeRoute };
    let index = 0;

    if (parts[index] === "library") {
        route.page = "library";
        index += 1;
    } else if (parts[index] === "playlist" && parts[index + 1]) {
        route.page = "library";
        route.playlistId = safeDecode(parts[index + 1]);
        index += 2;
    } else if (parts[index] === "search") {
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
    }
    return route;
}

function safeDecode(text: string) {
    try {
        return decodeURIComponent(text);
    } catch {
        return text;
    }
}
