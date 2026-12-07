export type ConfirmIcon = "delete" | "logout" | "reset" | "disconnect"

export type ConfirmDetail = {
    label: string
    value: string
    accent?: boolean
}

export type ConfirmOptions = {
    title: string
    text: string
    confirmText: string
    danger?: boolean
    icon?: ConfirmIcon
    details?: ConfirmDetail[]
    rememberKey?: string
}

export type ConfirmRequest = ConfirmOptions & {
    id: number
    resolve: (value: boolean) => void
}

const REMEMBER_PREFIX = "signal-skip-confirm:";

const listeners = new Set<(request: ConfirmRequest) => void>();
const dismissListeners = new Set<() => void>();
const openStateListeners = new Set<(isOpen: boolean) => void>();
let isConfirmOpen = false;
let lastId = 0;

export function subscribeConfirm(listener: (request: ConfirmRequest) => void) {
    listeners.add(listener);
    return () => {
        listeners.delete(listener);
    };
}

export function subscribeDismissConfirm(listener: () => void) {
    dismissListeners.add(listener);
    return () => {
        dismissListeners.delete(listener);
    };
}

export function dismissAllConfirms() {
    dismissListeners.forEach((listener) => listener());
}

export function setConfirmOpen(open: boolean) {
    if (isConfirmOpen === open) {
        return;
    }
    isConfirmOpen = open;
    openStateListeners.forEach((listener) => listener(open));
}

export function subscribeConfirmOpen(listener: (isOpen: boolean) => void) {
    openStateListeners.add(listener);
    return () => {
        openStateListeners.delete(listener);
    };
}

export function getConfirmOpen() {
    return isConfirmOpen;
}

function isSkipped(key: string) {
    try {
        return localStorage.getItem(REMEMBER_PREFIX + key) === "1";
    } catch {
        return false;
    }
}

export function rememberSkip(key: string) {
    try {
        localStorage.setItem(REMEMBER_PREFIX + key, "1");
    } catch {
        return;
    }
}

export function clearSkipConfirmStorage() {
    try {
        for (let i = localStorage.length - 1; i >= 0; i -= 1) {
            const key = localStorage.key(i);
            if (key && key.startsWith(REMEMBER_PREFIX)) {
                localStorage.removeItem(key);
            }
        }
    } catch {
        return;
    }
}

export function confirmAction(options: ConfirmOptions): Promise<boolean> {
    if (options.rememberKey && isSkipped(options.rememberKey)) {
        return Promise.resolve(true);
    }
    if (listeners.size === 0) {
        return Promise.resolve(window.confirm(options.title + "\n\n" + options.text));
    }
    return new Promise((resolve) => {
        lastId += 1;
        const request = { ...options, id: lastId, resolve };
        listeners.forEach((listener) => listener(request));
    });
}
