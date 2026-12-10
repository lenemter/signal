import { isSameOriginAudio } from "./audioLevels.ts";

const MEDIA_ERR_ABORTED = 1;
const MEDIA_ERR_NETWORK = 2;
const MEDIA_ERR_DECODE = 3;

function describeStatus(status: number) {
    if (status === 401 || status === 403) {
        return "Сервис не дал доступ к аудио: ссылка устарела или нужно заново подключить аккаунт";
    }
    if (status === 404) {
        return "Сервис не отдал аудио для этого трека: он недоступен в вашем регионе, по подписке или удалён";
    }
    if (status === 429) {
        return "Сервис временно ограничил запросы, попробуйте через минуту";
    }
    if (status >= 500) {
        return "Сервис музыки сейчас не отвечает, попробуйте позже";
    }
    return null;
}

async function probeStatus(src: string) {
    try {
        const response = await fetch(src, { headers: { Range: "bytes=0-1" } });
        void response.body?.cancel().catch(() => {});
        return response.ok ? null : response.status;
    } catch {
        return 0;
    }
}

export async function describeAudioError(audio: HTMLMediaElement, src: string) {
    if (!navigator.onLine) {
        return "Нет подключения к интернету";
    }
    const code = audio.error?.code;
    if (code === MEDIA_ERR_ABORTED) {
        return "Загрузка аудио прервалась";
    }
    if (code === MEDIA_ERR_DECODE) {
        return "Файл повреждён или браузер не может его декодировать";
    }
    if (isSameOriginAudio(src)) {
        const status = await probeStatus(src);
        if (status === 0) {
            return "Сервер не отвечает, проверьте соединение";
        }
        if (status !== null) {
            return describeStatus(status) ?? `Сервер вернул ошибку ${status}`;
        }
        if (code !== MEDIA_ERR_NETWORK) {
            return "Браузер не поддерживает формат этого файла";
        }
    }
    if (code === MEDIA_ERR_NETWORK) {
        return "Связь с сервером аудио оборвалась";
    }
    return "Источник не отдал аудио: ссылка устарела или трек недоступен";
}
