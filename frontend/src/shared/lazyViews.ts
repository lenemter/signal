import { lazyWithPreload } from "./lazyWithPreload.ts";

export const ArtistPage = lazyWithPreload(() => import("../pages/ArtistPage.tsx"));
export const LibraryPage = lazyWithPreload(() => import("../pages/LibraryPage.tsx"));
export const SearchResults = lazyWithPreload(() => import("../widgets/SearchResults.tsx"));
export const SourcesModal = lazyWithPreload(() => import("../widgets/SourcesModal.tsx"));
export const TrackEditModal = lazyWithPreload(() => import("../widgets/TrackEditModal.tsx"));

export const lazyViewPreloads = [
    SearchResults.preload,
    LibraryPage.preload,
    SourcesModal.preload,
    ArtistPage.preload,
    TrackEditModal.preload,
];
