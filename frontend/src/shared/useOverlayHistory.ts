import { useCallback, useEffect, useRef, useState } from "react";
import { normalizeHash, parseHash, routesEqual, routeToHash } from "./route.ts";
import type { Route } from "./route.ts";

export type Overlay = "player" | "queue" | "sources"
type OverlayItem = Overlay | "dialog"
type HistoryState = {
    overlayStack?: OverlayItem[]
    overlays?: Partial<Record<OverlayItem, boolean>>
} | null

function currentStack(): OverlayItem[] {
    const state = window.history.state as HistoryState;
    if (!state || typeof state !== "object") {
        return [];
    }
    if (Array.isArray(state.overlayStack)) {
        return state.overlayStack;
    }
    if (state.overlays) {
        const legacy: OverlayItem[] = [];
        if (state.overlays.player) legacy.push("player");
        if (state.overlays.queue) legacy.push("queue");
        if (state.overlays.sources) legacy.push("sources");
        if (state.overlays.dialog) legacy.push("dialog");
        return legacy;
    }
    return [];
}

export function useOverlayHistory(
    isMobile: boolean,
    hasDialog: boolean,
    onCloseDialogs: () => void,
) {
    const [route, setRoute] = useState<Route>(() => parseHash(window.location.hash));
    const [isSourcesOpen, setIsSourcesOpen] = useState(false);
    const [isPlayerExpanded, setIsPlayerExpanded] = useState(false);
    const [isSheetOpening, setIsSheetOpening] = useState(false);
    const [isSheetClosing, setIsSheetClosing] = useState(false);
    const [queueState, setQueueState] = useState<"closed" | "open" | "closing">("closed");

    const routeRef = useRef(route);
    const hasDialogRef = useRef(hasDialog);
    const pendingNavRef = useRef<string | null>(null);

    useEffect(() => {
        routeRef.current = route;
    }, [route]);

    useEffect(() => {
        hasDialogRef.current = hasDialog;
    }, [hasDialog]);

    useEffect(() => {
        if (!isSheetClosing) {
            return;
        }
        const timer = setTimeout(() => setIsSheetClosing(false), 220);
        return () => clearTimeout(timer);
    }, [isSheetClosing]);

    useEffect(() => {
        if (!isSheetOpening) {
            return;
        }
        const timer = setTimeout(() => setIsSheetOpening(false), 300);
        return () => clearTimeout(timer);
    }, [isSheetOpening]);

    useEffect(() => {
        if (queueState !== "closing") {
            return;
        }
        const timer = setTimeout(() => setQueueState("closed"), 200);
        return () => clearTimeout(timer);
    }, [queueState]);

    useEffect(() => {
        const stack = currentStack();
        const rawHash = window.location.hash;
        const canonical = rawHash ? normalizeHash(rawHash) : "";
        if (stack.length > 0 || (rawHash !== "" && rawHash !== canonical)) {
            window.history.replaceState(
                { overlayStack: [] },
                "",
                canonical || window.location.href,
            );
        }
    }, []);

    useEffect(() => {
        const stack = currentStack();
        const dialogIndex = stack.indexOf("dialog");
        if (hasDialog && dialogIndex === -1) {
            window.history.pushState(
                { overlayStack: [...stack, "dialog"] },
                "",
                window.location.href,
            );
        } else if (!hasDialog && dialogIndex !== -1) {
            window.history.go(-(stack.length - dialogIndex));
        }
    }, [hasDialog]);

    const applyStack = useCallback((stack: OverlayItem[]) => {
        const nextExpanded = stack.includes("player");
        setIsPlayerExpanded((wasExpanded) => {
            if (nextExpanded && !wasExpanded) {
                setIsSheetOpening(true);
            } else if (!nextExpanded && wasExpanded && isMobile) {
                setIsSheetClosing(true);
            }
            return nextExpanded;
        });
        const hasQueue = stack.includes("queue");
        setQueueState((state) => (hasQueue ? "open" : state === "open" ? "closing" : state));
        setIsSourcesOpen(stack.includes("sources"));
    }, [isMobile]);

    function navigate(next: Route, replace = false) {
        setRoute(next);
        const nextHash = routeToHash(next);
        const stack = currentStack();
        const currentHash = window.location.hash === "" ? "#/" : normalizeHash(window.location.hash);
        const sameRoute = routesEqual(next, routeRef.current) && currentHash === nextHash;

        if (stack.length === 0) {
            if (sameRoute) {
                return;
            }
            if (replace) {
                window.history.replaceState({ overlayStack: [] }, "", nextHash);
            } else {
                window.history.pushState({ overlayStack: [] }, "", nextHash);
            }
            return;
        }

        applyStack([]);
        if (!replace && sameRoute) {
            window.history.go(-stack.length);
            return;
        }
        if (stack.length === 1) {
            window.history.replaceState({ overlayStack: [] }, "", nextHash);
            return;
        }
        pendingNavRef.current = nextHash;
        window.history.go(-(stack.length - 1));
    }

    function openOverlay(name: Overlay) {
        const stack = currentStack();
        if (stack.includes(name)) {
            applyStack(stack);
            return;
        }
        const nextStack: OverlayItem[] = [...stack, name];
        window.history.pushState({ overlayStack: nextStack }, "", window.location.href);
        applyStack(nextStack);
    }

    function closeOverlay(name: Overlay) {
        const stack = currentStack();
        const index = stack.indexOf(name);
        if (index !== -1) {
            window.history.go(-(stack.length - index));
            return;
        }
        applyStack(stack.filter((item) => item !== name && !(name === "player" && item === "queue")));
    }

    useEffect(() => {
        function handlePop() {
            if (pendingNavRef.current !== null) {
                const targetHash = pendingNavRef.current;
                pendingNavRef.current = null;
                window.history.replaceState({ overlayStack: [] }, "", targetHash);
                setRoute(parseHash(targetHash));
                applyStack([]);
                onCloseDialogs();
                return;
            }

            setRoute(parseHash(window.location.hash));
            let stack = currentStack();
            if (stack.includes("dialog") && !hasDialogRef.current) {
                stack = stack.filter((item) => item !== "dialog");
                window.history.replaceState({ overlayStack: stack }, "", window.location.href);
            }
            applyStack(stack);
            if (!stack.includes("dialog")) {
                onCloseDialogs();
            }
        }
        window.addEventListener("popstate", handlePop);
        return () => window.removeEventListener("popstate", handlePop);
    }, [applyStack, onCloseDialogs]);

    return {
        route,
        navigate,
        isSourcesOpen,
        setIsSourcesOpen,
        isPlayerExpanded,
        isSheetOpening,
        isSheetClosing,
        queueState,
        isQueueOpen: queueState === "open",
        openOverlay,
        closeOverlay,
    };
}
