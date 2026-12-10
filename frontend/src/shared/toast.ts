export type ToastLink = {
    href: string
    label: string
}

export type ToastAction = {
    label: string
    onClick: () => void
}

export type ToastCountdown = {
    seconds: number
    format: (seconds: number) => string
    pausedText: string
    onHold?: (isHeld: boolean) => void
}

export type ToastOptions = {
    action?: ToastAction
    duration?: number
    countdown?: ToastCountdown
}

export type ToastMessage = {
    id: number
    text: string
    link?: ToastLink
    action?: ToastAction
    duration?: number
    countdown?: ToastCountdown
}

const listeners = new Set<(toast: ToastMessage) => void>();
let lastId = 0;

export function showToast(text: string, link?: ToastLink, options: ToastOptions = {}) {
    lastId += 1;
    const toast = { id: lastId, text, link, ...options };
    listeners.forEach((listener) => listener(toast));
}

export function subscribeToast(listener: (toast: ToastMessage) => void) {
    listeners.add(listener);
    return () => {
        listeners.delete(listener);
    };
}
