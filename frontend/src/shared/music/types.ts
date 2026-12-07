export type ServiceId = "yandex" | "spotify" | "soundcloud" | "youtube" | "vk" | "local"

export type SearchType = "track" | "album" | "artist" | "playlist"

export type PlaybackInfo = {
    kind: string
    ref: string
    direct_audio_url?: string | null
}

export type TrackRead = {
    id: number
    track_key: string | null
    service: ServiceId
    service_id: string
    title: string
    artist: string
    artists?: string[]
    artist_ids?: string[]
    cover: string
    duration: number
    sources: string[]
    source: string
    edited: boolean
    liked: boolean
    playback: PlaybackInfo | null
    direct_audio_url: string | null
    stream_url?: string | null
    external_url: string | null
}

export type AlbumRead = {
    id: number
    service: ServiceId
    service_id: string
    title: string
    subtitle: string
    artist?: string | null
    year?: number | null
    cover: string
    artwork_url?: string | null
    external_url?: string | null
    tracks_count?: number | null
    tracks?: TrackRead[] | null
}

export type ArtistRead = {
    service: ServiceId
    service_id: string
    name: string
    genres: string[]
    cover: string | null
    artwork_url?: string | null
    external_url: string | null
}

export type ArtistSourceRead = {
    service: ServiceId
    service_id: string
    name: string
    cover: string | null
    external_url: string | null
}

export type ArtistAlbumSourceRead = {
    service: ServiceId
    service_id: string
    external_url: string | null
}

export type ArtistAlbumRead = AlbumRead & {
    sources: ArtistAlbumSourceRead[]
}

export type ArtistProfileRead = {
    name: string
    service: ServiceId
    service_id: string
    genres: string[]
    cover: string | null
    artwork_url?: string | null
    external_url: string | null
    description: string | null
    subscribers: string | number | null
    sources: ArtistSourceRead[]
    albums: ArtistAlbumRead[]
    top_tracks: TrackRead[]
    related_artists: ArtistRead[]
    errors: ServiceError[]
}

export type ArtistRadioResponse = {
    tracks: TrackRead[]
    errors: ServiceError[]
}

export type PlaylistSearchResult = {
    id: number
    service: ServiceId
    service_id: string
    name: string
    title?: string
    cover: string
    artwork_url?: string | null
    description: string | null
    owner_name?: string | null
    tracks_count: number | null
    external_url?: string | null
}

export type PlaylistRead = {
    id: number
    service: ServiceId
    service_id: string
    name: string
    cover: string
    artwork_url: string | null
    description: string | null
    owner_name: string | null
    tracks_count: number | null
    external_url: string | null
    hidden?: boolean
    tracks: TrackRead[] | null
}

export type ServiceError = {
    service: ServiceId
    kind: string
    message: string
    status_code: number | null
}

export type MusicSearchResponse = {
    query: string
    tracks: TrackRead[]
    albums: AlbumRead[]
    artists: ArtistRead[]
    playlists: PlaylistSearchResult[]
    errors: ServiceError[]
    has_more?: boolean
}

export type MyPlaylistsResponse = {
    items: PlaylistRead[]
    errors: ServiceError[]
}

export type MyFavoritesResponse = {
    items: TrackRead[]
    errors: ServiceError[]
}

export type ServiceItem = {
    code: string
    name: string
    shortName: string
    service: ServiceId
    online: boolean
}

export type ServiceConnection = {
    service: ServiceId
    code: string
    name: string
    connected: boolean
    is_active: boolean
    account_name: string | null
    account_id: string | null
}

export type DeviceCode = {
    device_code: string
    user_code: string
    verification_url: string
    expires_in: number
    interval: number
}

export type TrackRef = {
    service: string
    service_id: string
    title?: string
    artist?: string
    cover?: string
    duration?: number
}

export type UserPlaylistRead = {
    id: number
    name: string
    tracks_count: number
    duration: number
    covers: string[]
    created_at: string
    updated_at: string
}

export type PlaylistPlayRead = {
    playlist_id: string
    played_at: string
}

export type TrackTrimRead = {
    track_key: string
    service: string
    service_id: string
    start: number
    end: number
    updated_at: string
}

export type FeedbackAction = "play_start" | "play_complete" | "skip" | "dislike" | "undislike"

export type RecommendationFeedbackRequest = {
    service: ServiceId
    service_id: string
    action: FeedbackAction
    listened_ms?: number
    duration_ms?: number
    title?: string
    artist?: string
}

export type RecommendationFeedbackResponse = {
    service: string
    service_id: string
    play_count: number
    complete_count: number
    skip_count: number
    disliked: boolean
}

export type WaveResponse = {
    seed: string
    date: string
    title: string
    description: string
    tracks: TrackRead[]
    duration: number
    cached: boolean
}

export type WaveNextResponse = {
    tracks: TrackRead[]
}
