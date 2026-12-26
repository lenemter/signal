import { afterEach, describe, expect, it, vi } from "vitest";
import {
    clearSkipConfirmStorage,
    confirmAction,
    dismissAllConfirms,
    getConfirmOpen,
    rememberSkip,
    setConfirmOpen,
    subscribeConfirm,
    subscribeConfirmOpen,
    subscribeDismissConfirm,
} from "./confirm.ts";

describe("confirm helpers", () => {
    afterEach(() => {
        vi.restoreAllMocks();
        setConfirmOpen(false);
    });

    it("resolves immediately when rememberKey is skipped and clears skip keys only", async () => {
        localStorage.setItem("unrelated", "1");
        rememberSkip("delete-playlist");

        expect(await confirmAction({
            title: "Delete?",
            text: "Sure?",
            confirmText: "Yes",
            rememberKey: "delete-playlist",
        })).toBe(true);

        clearSkipConfirmStorage();
        expect(localStorage.getItem("unrelated")).toBe("1");

        const windowConfirm = vi.spyOn(window, "confirm").mockReturnValue(false);
        expect(await confirmAction({
            title: "Delete?",
            text: "Sure?",
            confirmText: "Yes",
            rememberKey: "delete-playlist",
        })).toBe(false);
        expect(windowConfirm).toHaveBeenCalledWith("Delete?\n\nSure?");
    });

    it("dispatches requests to subscribers and resolves with caller decision", async () => {
        const unsubscribe = subscribeConfirm((req) => {
            expect(req.title).toBe("Disconnect");
            req.resolve(true);
        });

        expect(await confirmAction({
            title: "Disconnect",
            text: "Remove account?",
            confirmText: "Disconnect",
        })).toBe(true);

        unsubscribe();
    });

    it("tracks open state and notifies dismiss listeners", () => {
        const openListener = vi.fn();
        const dismissListener = vi.fn();
        const offOpen = subscribeConfirmOpen(openListener);
        const offDismiss = subscribeDismissConfirm(dismissListener);

        setConfirmOpen(true);
        setConfirmOpen(true);
        expect(getConfirmOpen()).toBe(true);
        expect(openListener).toHaveBeenCalledTimes(1);
        expect(openListener).toHaveBeenCalledWith(true);

        dismissAllConfirms();
        expect(dismissListener).toHaveBeenCalledTimes(1);

        offOpen();
        offDismiss();
    });
});
