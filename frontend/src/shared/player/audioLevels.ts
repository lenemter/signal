export type AudioLevels = {
    bass: number
    mid: number
    high: number
    live: boolean
}

let context: AudioContext | null = null;
let analyser: AnalyserNode | null = null;
let data: Uint8Array<ArrayBuffer> | null = null;
let activeElement: HTMLMediaElement | null = null;
const connected = new WeakSet<HTMLMediaElement>();

export function isSameOriginAudio(src: string) {
    if (!src) {
        return false;
    }
    try {
        return new URL(src, window.location.href).origin === window.location.origin;
    } catch {
        return false;
    }
}

export function isAnalysedAudio(audio: HTMLMediaElement) {
    return connected.has(audio);
}

export function trackAudioElement(audio: HTMLMediaElement) {
    if (connected.has(audio)) {
        activeElement = audio;
        void context?.resume().catch(() => {});
        return;
    }
    activeElement = null;
    if (!isSameOriginAudio(audio.src) || typeof window.AudioContext !== "function") {
        return;
    }
    context ??= new window.AudioContext();
    const ctx = context;
    ctx.resume().then(() => {
        if (ctx.state !== "running" || connected.has(audio) || !isSameOriginAudio(audio.src)) {
            return;
        }
        if (!analyser) {
            analyser = ctx.createAnalyser();
            analyser.fftSize = 1024;
            analyser.smoothingTimeConstant = 0.9;
            analyser.connect(ctx.destination);
            data = new Uint8Array(new ArrayBuffer(analyser.frequencyBinCount));
        }
        const source = ctx.createMediaElementSource(audio);
        source.connect(analyser);
        connected.add(audio);
        activeElement = audio;
    }).catch(() => {});
}

export function releaseAudioElement(audio: HTMLMediaElement) {
    if (activeElement === audio) {
        activeElement = null;
    }
}

function average(values: Uint8Array, from: number, to: number) {
    let sum = 0;
    for (let i = from; i < to; i++) {
        sum += values[i];
    }
    return sum / Math.max(1, to - from) / 255;
}

export function readAudioLevels(): AudioLevels {
    if (!analyser || !data || !activeElement || activeElement.paused) {
        return { bass: 0, mid: 0, high: 0, live: false };
    }
    analyser.getByteFrequencyData(data);
    return {
        bass: average(data, 1, 6),
        mid: average(data, 6, 48),
        high: average(data, 48, 200),
        live: true,
    };
}
