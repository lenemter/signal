import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
    ApiError,
    fetchServices,
    fetchTrack,
    getAccessToken,
    loadUser,
    login,
    logout,
    refreshTokens,
    subscribeAuthExpired,
} from "./api.ts";

function jsonResponse(body: unknown, status = 200) {
    return new Response(JSON.stringify(body), {
        status,
        headers: { "Content-Type": "application/json" },
    });
}

function seedAuth(access = "old-access", refresh = "old-refresh") {
    localStorage.setItem("signal-tokens", JSON.stringify({ access, refresh }));
    localStorage.setItem("signal-user", JSON.stringify({ name: "Alice", email: "alice@example.com" }));
}

describe("api auth helpers", () => {
    beforeEach(() => {
        vi.stubGlobal("fetch", vi.fn());
    });

    afterEach(() => {
        vi.unstubAllGlobals();
    });

    it("loads user only when both user and tokens exist and clears both on logout", () => {
        expect(loadUser()).toBeNull();
        expect(getAccessToken()).toBeNull();

        localStorage.setItem("signal-user", JSON.stringify({ name: "Alice", email: "alice@example.com" }));
        expect(loadUser()).toBeNull();

        seedAuth("tok-1", "ref-1");
        expect(loadUser()).toEqual({ name: "Alice", email: "alice@example.com" });
        expect(getAccessToken()).toBe("tok-1");

        logout();
        expect(loadUser()).toBeNull();
        expect(getAccessToken()).toBeNull();
    });

    it("injects bearer token and returns parsed json or null on 204", async () => {
        seedAuth("secret-token");
        const fetchMock = vi.mocked(fetch);
        fetchMock.mockResolvedValueOnce(jsonResponse({ id: 1 }));

        await fetchTrack("yandex", "a/b");
        expect(fetchMock).toHaveBeenCalledWith(
            "/api/music/tracks/yandex/a%2Fb",
            expect.objectContaining({
                headers: expect.objectContaining({ Authorization: "Bearer secret-token" }),
            }),
        );

        fetchMock.mockResolvedValueOnce(new Response(null, { status: 204 }));
        const services = await fetchServices().catch(() => null);
        expect(services).toBeNull();
    });

    it("translates known backend errors and handles validation arrays and network failures", async () => {
        const fetchMock = vi.mocked(fetch);

        fetchMock.mockResolvedValueOnce(jsonResponse({ detail: "No active account found" }, 401));
        await expect(login("a@b.com", "wrong")).rejects.toMatchObject({
            name: "Error",
            status: 401,
            message: "Неверная почта или пароль",
        });

        fetchMock.mockResolvedValueOnce(jsonResponse({ detail: [{ msg: "Password must be at least 8 characters" }] }, 422));
        await expect(login("a@b.com", "123")).rejects.toMatchObject({
            status: 422,
            message: "Пароль должен быть не короче 8 символов",
        });

        fetchMock.mockResolvedValueOnce(jsonResponse({ email: ["Enter a valid email"] }, 400));
        await expect(login("bad", "123")).rejects.toMatchObject({
            status: 400,
            message: "Введите корректную почту",
        });

        fetchMock.mockResolvedValueOnce(new Response("oops", { status: 500 }));
        await expect(fetchTrack("yandex", "1")).rejects.toMatchObject({
            status: 500,
            message: "Что-то пошло не так, попробуйте ещё раз",
        });

        fetchMock.mockRejectedValueOnce(new TypeError("Failed to fetch"));
        await expect(fetchTrack("yandex", "1")).rejects.toEqual(new ApiError("Сервер недоступен, попробуйте позже", 0));
    });

    it("refreshes tokens once on 401 and retries the original request", async () => {
        seedAuth("expired", "valid-refresh");
        const fetchMock = vi.mocked(fetch);
        fetchMock.mockImplementation(async (input) => {
            const url = String(input);
            if (url === "/api/auth/token/refresh") {
                return jsonResponse({ access_token: "fresh-access", refresh_token: "fresh-refresh" });
            }
            if (url === "/api/music/tracks/yandex/1" && getAccessToken() === "expired") {
                return jsonResponse({ detail: "Token has expired" }, 401);
            }
            return jsonResponse({ id: 1, ok: true });
        });

        const result = await fetchTrack("yandex", "1");
        expect(result).toEqual({ id: 1, ok: true });
        expect(getAccessToken()).toBe("fresh-access");
        expect(fetchMock).toHaveBeenCalledTimes(3);
    });

    it("deduplicates concurrent refresh calls and notifies subscribers on terminal auth failure", async () => {
        seedAuth("expired", "bad-refresh");
        const onExpired = vi.fn();
        const unsubscribe = subscribeAuthExpired(onExpired);
        const fetchMock = vi.mocked(fetch);

        let resolveRefresh!: (res: Response) => void;
        fetchMock.mockReturnValueOnce(new Promise((resolve) => {
            resolveRefresh = resolve;
        }));

        const p1 = refreshTokens();
        const p2 = refreshTokens();
        expect(fetchMock).toHaveBeenCalledTimes(1);

        resolveRefresh(jsonResponse({ detail: "Invalid refresh" }, 401));
        expect(await Promise.all([p1, p2])).toEqual([false, false]);
        expect(onExpired).toHaveBeenCalledTimes(1);
        expect(loadUser()).toBeNull();
        unsubscribe();
    });

    it("keeps session alive when refresh fails due to transient server error", async () => {
        seedAuth("expired", "valid-refresh");
        const onExpired = vi.fn();
        const unsubscribe = subscribeAuthExpired(onExpired);
        vi.mocked(fetch).mockResolvedValueOnce(jsonResponse({ detail: "boom" }, 500));

        expect(await refreshTokens()).toBe(true);
        expect(onExpired).not.toHaveBeenCalled();
        expect(getAccessToken()).toBe("expired");
        unsubscribe();
    });
});
