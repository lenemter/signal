import { resizeImage } from "./audioTags.ts";
import { coverUrl, templateKey } from "./coverTemplates.ts";
import {
    createUpload,
    fetchUpload,
    fetchUploadList,
    removeUpload,
    removeUploadCover,
    setUploadCoverImage,
    setUploadCoverTemplate,
    updateUpload,
} from "./api.ts";
import type { UserFileRead } from "./api.ts";
import type { UserFile } from "./types.ts";

export type TrackInfo = {
    title?: string
    artist?: string
    cover?: Blob | null | number
}

const MAX_SIZE = 50 * 1024 * 1024;
const FORMATS = ["MP3", "WAV", "FLAC", "OGG", "M4A", "AAC"];

function fileFromRead(item: UserFileRead): UserFile {
    return {
        id: item.id,
        name: item.name,
        type: item.type,
        duration: item.duration,
        size: item.size,
        audioUrl: item.audio_url,
        isEdited: item.is_edited,
        artist: item.artist,
        cover: coverUrl(item.cover_url),
    };
}

function getFormat(fileName: string) {
    const dot = fileName.lastIndexOf(".");
    return dot === -1 ? "" : fileName.slice(dot + 1).toUpperCase();
}

export async function fetchUploads(): Promise<UserFile[]> {
    const list = await fetchUploadList();
    return list.map(fileFromRead);
}

export async function uploadAudioFile(file: File): Promise<UserFile> {
    if (!FORMATS.includes(getFormat(file.name))) {
        throw new Error("Такой формат не поддерживается — нужен MP3, WAV, FLAC, OGG, M4A или AAC");
    }
    if (file.size > MAX_SIZE) {
        throw new Error("Файл больше 50 МБ");
    }
    return fileFromRead(await createUpload(file, file.name));
}

export async function getUploadAudioUrl(id: number): Promise<string | undefined> {
    try {
        return (await fetchUpload(id)).audio_url;
    } catch {
        return undefined;
    }
}

export async function deleteUpload(id: number) {
    await removeUpload(id);
}

export async function saveTrackInfo(file: UserFile, info: TrackInfo): Promise<UserFile> {
    let result: UserFileRead | null = null;

    const titleChanged = info.title !== undefined && info.title !== file.name;
    const artistChanged = info.artist !== undefined && info.artist !== file.artist;
    if (titleChanged || artistChanged) {
        result = await updateUpload(file.id, { title: info.title, artist: info.artist });
    }

    if (typeof info.cover === "number") {
        result = await setUploadCoverTemplate(file.id, templateKey(info.cover));
    } else if (info.cover instanceof Blob) {
        const resized = await resizeImage(info.cover, 600);
        result = await setUploadCoverImage(file.id, await (await fetch(resized)).blob());
    } else if (info.cover === null) {
        result = await removeUploadCover(file.id);
    }

    return result ? fileFromRead(result) : file;
}
