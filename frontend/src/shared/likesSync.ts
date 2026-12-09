import { fetchLikedPage } from "./api.ts";
import { syncLikedCache } from "./favorites.ts";
import { trackFromRead } from "./music/convert.ts";
import type { TrackRead } from "./music/types.ts";

const PAGE_SIZE = 100;
const MAX_PAGES = 5;

async function fetchAllLiked() {
    const items: TrackRead[] = [];
    for (let page = 0; page < MAX_PAGES; page++) {
        const chunk = await fetchLikedPage(page * PAGE_SIZE, PAGE_SIZE);
        items.push(...chunk);
        if (chunk.length < PAGE_SIZE) {
            break;
        }
    }
    return items.map(trackFromRead);
}

export function syncLikes() {
    return syncLikedCache(fetchAllLiked);
}
