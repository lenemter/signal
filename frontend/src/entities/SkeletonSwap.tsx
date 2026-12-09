import { useState } from "react";
import type { ReactNode } from "react";

type SkeletonSwapProps = {
    isLoading: boolean
    skeleton: ReactNode
    children: ReactNode
    className?: string
}

function SkeletonSwap({ isLoading, skeleton, children, className = "skeleton-stack" }: SkeletonSwapProps) {
    const [wasLoading, setWasLoading] = useState(isLoading);
    const [isLeaving, setIsLeaving] = useState(false);
    if (wasLoading !== isLoading) {
        setWasLoading(isLoading);
        setIsLeaving(!isLoading);
    }

    return (
        <div className={"skeleton-swap " + className}>
            {isLoading ? skeleton : children}
            {!isLoading && isLeaving && (
                <div
                    className={"skeleton-swap-ghost " + className}
                    aria-hidden="true"
                    onAnimationEnd={(event) => {
                        if (event.target === event.currentTarget) {
                            setIsLeaving(false);
                        }
                    }}
                >
                    {skeleton}
                </div>
            )}
        </div>
    );
}

export default SkeletonSwap
