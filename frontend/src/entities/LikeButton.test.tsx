import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { likeTrack, unlikeTrack } from "../shared/api.ts";
import { clearLikedCache, setLikedCache } from "../shared/favorites.ts";
import type { Track } from "../shared/types.ts";
import LikeButton from "./LikeButton.tsx";

vi.mock("../shared/api.ts", () => ({
    likeTrack: vi.fn(),
    unlikeTrack: vi.fn(),
}));

function makeTrack(overrides: Partial<Track> = {}): Track {
    return {
        id: "yandex:1",
        title: "Track 1",
        artist: "Artist 1",
        cover: "",
        duration: 180,
        sources: ["ЯМ"],
        source: "ЯМ",
        service: "yandex",
        serviceId: "1",
        ...overrides,
    };
}

describe("LikeButton", () => {
    beforeEach(() => {
        clearLikedCache();
    });

    it("renders unliked state and likes on click while stopping propagation", () => {
        vi.mocked(likeTrack).mockResolvedValueOnce({} as never);
        const onParentClick = vi.fn();
        const track = makeTrack();

        render(
            <div onClick={onParentClick}>
                <LikeButton track={track} />
            </div>,
        );

        const button = screen.getByRole("button", { name: "В избранное" });
        expect(button).not.toHaveClass("liked");

        fireEvent.click(button);
        expect(onParentClick).not.toHaveBeenCalled();
        expect(likeTrack).toHaveBeenCalledTimes(1);
        expect(screen.getByRole("button", { name: "Убрать из избранного" })).toHaveClass("liked");
    });

    it("renders liked state when track is in liked cache and unlikes on click", () => {
        vi.mocked(unlikeTrack).mockResolvedValueOnce({} as never);
        const track = makeTrack();
        setLikedCache([track]);

        render(<LikeButton track={track} />);
        const button = screen.getByRole("button", { name: "Убрать из избранного" });
        expect(button).toHaveClass("liked");

        fireEvent.click(button);
        expect(unlikeTrack).toHaveBeenCalledWith("yandex", "1");
        expect(screen.getByRole("button", { name: "В избранное" })).not.toHaveClass("liked");
    });
});
