import { fireEvent, render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import Cover from "./Cover.tsx";

describe("Cover", () => {
    it("falls back from sized url to original, then fallback, then broken state", () => {
        const sizedInput = "https://avatars.yandex.net/get-music-content/1/2/200x200";
        const fallback = "https://example.com/fallback.jpg";

        const { container } = render(<Cover src={sizedInput} size="card" fallback={fallback} />);
        const root = container.firstElementChild as HTMLElement;
        expect(root).toHaveClass("cover", "card", "cover-loading");

        let img = container.querySelector("img") as HTMLImageElement;
        expect(img.src).toBe("https://avatars.yandex.net/get-music-content/1/2/600x600");

        fireEvent.error(img);
        img = container.querySelector("img") as HTMLImageElement;
        expect(img.src).toBe(sizedInput);

        fireEvent.error(img);
        img = container.querySelector("img") as HTMLImageElement;
        expect(img.src).toBe(fallback);

        fireEvent.error(img);
        expect(container.querySelector("img")).toBeNull();
        expect(root).toHaveClass("cover-broken");
    });

    it("removes loading state after load and renders grain overlay unless onAccent", () => {
        const { container, rerender } = render(<Cover src="https://example.com/ok.jpg" size="row" />);
        const root = container.firstElementChild as HTMLElement;
        const img = container.querySelector("img") as HTMLImageElement;

        fireEvent.load(img);
        expect(img).toHaveClass("cover-fade");
        expect(container.querySelector(".grain")).not.toBeNull();

        fireEvent.animationEnd(img);
        expect(root).not.toHaveClass("cover-loading");
        expect(img).not.toHaveClass("hidden");
        expect(img).not.toHaveClass("cover-fade");

        rerender(<Cover src="https://example.com/ok.jpg" size="row" onAccent />);
        expect(container.querySelector(".grain")).toBeNull();
    });
});
