import { useEffect, useRef, useState } from "react";
import { subscribeToast } from "../shared/toast.ts";
import type { ToastMessage } from "../shared/toast.ts";

const SHOW_TIME = 2600;
const HIDE_TIME = 200;
const SHOW_TIME_WITH_LINK = 6000;
const TICK = 200;

function showTimeOf(toast: ToastMessage) {
    if (toast.countdown) {
        return toast.countdown.seconds * 1000;
    }
    return toast.duration ?? Math.max(toast.link ? SHOW_TIME_WITH_LINK : SHOW_TIME, toast.text.length * 55);
}

function Toast() {
    const [toast, setToast] = useState<ToastMessage | null>(null);
    const [isHiding, setIsHiding] = useState(false);
    const [isHovered, setIsHovered] = useState(false);
    const [remaining, setRemaining] = useState(0);
    const toastRef = useRef<ToastMessage | null>(null);

    useEffect(() => subscribeToast((next) => {
        toastRef.current?.countdown?.onHold?.(false);
        toastRef.current = next;
        setIsHiding(false);
        setIsHovered(false);
        setRemaining(showTimeOf(next));
        setToast(next);
    }), []);

    useEffect(() => {
        if (!toast || isHiding || isHovered) {
            return;
        }
        const id = setInterval(() => {
            setRemaining((value) => {
                const next = Math.max(0, value - TICK);
                if (next === 0) {
                    setIsHiding(true);
                }
                return next;
            });
        }, TICK);
        return () => clearInterval(id);
    }, [toast, isHiding, isHovered]);

    useEffect(() => {
        if (!isHiding) {
            return;
        }
        const id = setTimeout(() => {
            toastRef.current = null;
            setToast(null);
        }, HIDE_TIME);
        return () => clearTimeout(id);
    }, [isHiding]);

    if (!toast) {
        return null;
    }

    const hover = (value: boolean) => {
        if (isHiding) {
            return;
        }
        setIsHovered(value);
        toast.countdown?.onHold?.(value);
    };

    const countdown = toast.countdown;

    return (
        <div
            key={toast.id}
            className={isHiding ? "toast hiding" : "toast"}
            role="status"
            aria-live="polite"
            onMouseEnter={() => hover(true)}
            onMouseLeave={() => hover(false)}
        >
            <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="M14.7 6.3a4 4 0 0 0-5.4 5.4L4 17l3 3 5.3-5.3a4 4 0 0 0 5.4-5.4l-2.5 2.5-2.4-.6-.6-2.4z"/>
            </svg>
            <span className="toast-text">
                {toast.text}
                {countdown && (
                    <span className="toast-countdown">
                        {" "}
                        {isHovered ? countdown.pausedText : countdown.format(Math.max(1, Math.ceil(remaining / 1000)))}
                    </span>
                )}
            </span>
            {toast.link && (
                <a className="toast-link" href={toast.link.href} target="_blank" rel="noreferrer">{toast.link.label}</a>
            )}
            {toast.action && (
                <button
                    type="button"
                    className="toast-link toast-action"
                    onClick={() => {
                        toast.action?.onClick();
                        setIsHiding(true);
                    }}
                >
                    {toast.action.label}
                </button>
            )}
        </div>
    )
}

export default Toast
