import { useEffect, useRef, useState } from "react";

const DEFAULT_ROW_STEP = 62;
const WINDOW_THRESHOLD = 60;

function getScrollParent(element: HTMLElement | null): HTMLElement | null {
    let parent = element?.parentElement ?? null;
    while (parent) {
        const style = getComputedStyle(parent);
        if (style.overflowY === "auto" || style.overflowY === "scroll") {
            return parent;
        }
        parent = parent.parentElement;
    }
    return null;
}

export function useVirtualWindow(total: number, overscan = 8) {
    const listRef = useRef<HTMLOListElement | null>(null);
    const [windowState, setWindowState] = useState({ start: 0, end: Math.min(total, 40), step: DEFAULT_ROW_STEP });

    useEffect(() => {
        if (total <= WINDOW_THRESHOLD) {
            return;
        }

        let raf = 0;
        const scrollParent = getScrollParent(listRef.current);

        const update = () => {
            raf = 0;
            const list = listRef.current;
            if (!list) {
                return;
            }
            let step = DEFAULT_ROW_STEP;
            const firstItem = list.firstElementChild;
            if (firstItem) {
                const gap = parseFloat(getComputedStyle(list).rowGap) || 0;
                const measured = firstItem.getBoundingClientRect().height + gap;
                if (measured > 20) {
                    step = measured;
                }
            }

            const rect = list.getBoundingClientRect();
            const parentRect = scrollParent ? scrollParent.getBoundingClientRect() : null;
            const viewTop = parentRect ? parentRect.top : 0;
            const viewBottom = parentRect ? parentRect.bottom : window.innerHeight;

            const visibleTop = Math.max(0, viewTop - rect.top);
            const visibleBottom = Math.max(0, viewBottom - rect.top);

            const nextStart = Math.max(0, Math.floor(visibleTop / step) - overscan);
            const nextEnd = Math.min(total, Math.ceil(visibleBottom / step) + overscan);

            setWindowState((prev) =>
                prev.start === nextStart && prev.end === nextEnd && prev.step === step
                    ? prev
                    : { start: nextStart, end: nextEnd, step },
            );
        };

        const schedule = () => {
            if (!raf) {
                raf = requestAnimationFrame(update);
            }
        };

        update();
        const scrollTarget: HTMLElement | Window = scrollParent ?? window;
        scrollTarget.addEventListener("scroll", schedule, { passive: true });
        window.addEventListener("resize", schedule, { passive: true });
        return () => {
            if (raf) {
                cancelAnimationFrame(raf);
            }
            scrollTarget.removeEventListener("scroll", schedule);
            window.removeEventListener("resize", schedule);
        };
    }, [total, overscan]);

    if (total <= WINDOW_THRESHOLD) {
        return { listRef, start: 0, end: total, paddingTop: 0, paddingBottom: 0 };
    }

    const start = Math.min(windowState.start, total);
    const end = Math.min(Math.max(windowState.end, start), total);
    const step = windowState.step;

    return {
        listRef,
        start,
        end,
        paddingTop: start * step,
        paddingBottom: Math.max(0, (total - end) * step),
    };
}
